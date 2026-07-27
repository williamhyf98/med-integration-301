from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Iterator, Tuple

import pytest
from fastapi.testclient import TestClient


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ingestion import AttachmentService, IngestionConfig  # noqa: E402


@pytest.fixture(scope="module")
def serve_vllm_module(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    db_file = tmp_path_factory.mktemp("runtime_config_api") / "history.db"
    env_overrides = {
        "DB_FILE": str(db_file),
        "DEMO_SKIP_MODEL_STARTUP": "1",
    }
    previous = {name: os.environ.get(name) for name in env_overrides}
    os.environ.update(env_overrides)
    try:
        yield importlib.import_module("serve_vllm")
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@pytest.fixture
def runtime_client(
    tmp_path: Path,
    serve_vllm_module: Any,
) -> Iterator[Tuple[TestClient, AttachmentService]]:
    previous_service = serve_vllm_module.ATTACHMENT_SERVICE
    service = AttachmentService(
        IngestionConfig(root=tmp_path / "attachment_store")
    )
    serve_vllm_module.ATTACHMENT_SERVICE = service
    client = TestClient(serve_vllm_module.app)
    try:
        yield client, service
    finally:
        client.close()
        serve_vllm_module.ATTACHMENT_SERVICE = previous_service


def test_runtime_config_get_returns_defaults(
    runtime_client: Tuple[TestClient, AttachmentService],
) -> None:
    client, _ = runtime_client
    response = client.get("/runtime-config")

    assert response.status_code == 200
    assert response.json() == {
        "attachments": {
            "max_file_bytes": 64 * 1024 * 1024,
            "max_batch_bytes": 256 * 1024 * 1024,
            "max_files": 64,
            "max_depth": 8,
            "max_text_chars": 6_000,
            "max_chat_summary_chars": 12_000,
            "max_chat_batches": 16,
            "max_dicom_frames_per_file": 8,
            "max_dicom_model_images": 64,
            "max_image_long_side": 1600,
            "max_history_images": 0,
        },
        "persistence": "process_runtime",
    }


def test_runtime_config_put_updates_only_dicom_budgets(
    runtime_client: Tuple[TestClient, AttachmentService],
) -> None:
    client, service = runtime_client
    before = service.get_runtime_config()
    env_before = {
        "DIALOGUE_ATTACHMENT_DICOM_FRAMES_PER_FILE": os.environ.get(
            "DIALOGUE_ATTACHMENT_DICOM_FRAMES_PER_FILE"
        ),
        "DIALOGUE_ATTACHMENT_MAX_DICOM_IMAGES": os.environ.get(
            "DIALOGUE_ATTACHMENT_MAX_DICOM_IMAGES"
        ),
    }

    response = client.put(
        "/runtime-config",
        json={
            "attachments": {
                "max_dicom_frames_per_file": 32,
                "max_dicom_model_images": 7,
                "max_image_long_side": 1024,
                "max_history_images": 4,
            }
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["persistence"] == "process_runtime"
    assert body["attachments"]["max_dicom_frames_per_file"] == 32
    assert body["attachments"]["max_dicom_model_images"] == 7
    assert body["attachments"]["max_image_long_side"] == 1024
    assert body["attachments"]["max_history_images"] == 4
    assert body["attachments"]["max_file_bytes"] == before.max_file_bytes
    updated = service.get_runtime_config()
    assert updated.root == before.root
    assert updated.max_dicom_frames_per_file == 32
    assert updated.max_dicom_model_images == 7
    assert updated.max_image_long_side == 1024
    assert updated.max_history_images == 4

    partial_response = client.put(
        "/runtime-config",
        json={"attachments": {"max_dicom_model_images": 3}},
    )
    assert partial_response.status_code == 200
    partial_attachments = partial_response.json()["attachments"]
    assert partial_attachments["max_dicom_frames_per_file"] == 32
    assert partial_attachments["max_dicom_model_images"] == 3
    assert partial_attachments["max_image_long_side"] == 1024
    assert partial_attachments["max_history_images"] == 4
    assert {
        name: os.environ.get(name)
        for name in env_before
    } == env_before


@pytest.mark.parametrize(
    "attachments",
    [
        {"max_dicom_frames_per_file": 0},
        {"max_dicom_frames_per_file": 65},
        {"max_dicom_frames_per_file": True},
        {"max_dicom_frames_per_file": 1.5},
        {"max_dicom_model_images": 0},
        {"max_dicom_model_images": 257},
        {"max_dicom_model_images": "64"},
        {"max_image_long_side": 128},
        {"max_image_long_side": 5000},
        {"max_history_images": -1},
        {"max_history_images": 257},
    ],
)
def test_runtime_config_put_rejects_invalid_ranges_and_types(
    runtime_client: Tuple[TestClient, AttachmentService],
    attachments: dict,
) -> None:
    client, service = runtime_client
    before = service.get_runtime_config()

    response = client.put(
        "/runtime-config",
        json={"attachments": attachments},
    )

    assert response.status_code == 400
    assert service.get_runtime_config() is before


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"attachments": {}, "unexpected": 1},
        {"attachments": {"max_files": 2}},
        {"attachments": []},
    ],
)
def test_runtime_config_put_rejects_unknown_or_malformed_fields(
    runtime_client: Tuple[TestClient, AttachmentService],
    payload: Any,
) -> None:
    client, _ = runtime_client
    response = client.put("/runtime-config", json=payload)
    assert response.status_code == 400
