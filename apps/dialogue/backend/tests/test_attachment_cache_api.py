from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterator, Tuple

import pytest
from fastapi.testclient import TestClient


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ingestion import AttachmentInput, AttachmentService, IngestionConfig  # noqa: E402


@pytest.fixture(scope="module")
def serve_vllm_module(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    db_file = tmp_path_factory.mktemp("attachment_cache_api") / "history.db"
    overrides = {
        "DB_FILE": str(db_file),
        "DEMO_SKIP_MODEL_STARTUP": "1",
        "DIALOGUE_ATTACHMENT_ORPHAN_GRACE_SEC": "0",
    }
    previous = {name: os.environ.get(name) for name in overrides}
    os.environ.update(overrides)
    try:
        yield importlib.import_module("serve_vllm")
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@pytest.fixture
def cache_client(
    tmp_path: Path,
    serve_vllm_module: Any,
) -> Iterator[Tuple[TestClient, AttachmentService, Any]]:
    module = serve_vllm_module
    previous_service = module.ATTACHMENT_SERVICE
    previous_grace = module.ATTACHMENT_ORPHAN_GRACE_SEC
    previous_db = module.DB_FILE
    service = AttachmentService(IngestionConfig(root=tmp_path / "attachment_store"))
    module.ATTACHMENT_SERVICE = service
    module.ATTACHMENT_ORPHAN_GRACE_SEC = 0
    module.DB_FILE = str(tmp_path / "history.db")
    module.init_db()
    module.migrate_db()
    client = TestClient(module.app)
    try:
        yield client, service, module
    finally:
        client.close()
        module.ATTACHMENT_SERVICE = previous_service
        module.ATTACHMENT_ORPHAN_GRACE_SEC = previous_grace
        module.DB_FILE = previous_db


def _insert_message(module: Any, session_id: str, batch_ids: list[str], title: str | None = None) -> None:
    snapshots = [
        {"batch_id": batch_id, "artifacts": [], "summary_text": "", "warnings": []}
        for batch_id in batch_ids
    ]
    conn = module._db_connect()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO sessions (id, title) VALUES (?, ?)",
            (session_id, title or f"[CHAT] {session_id}"),
        )
        conn.execute(
            "INSERT INTO messages (session_id, role, content, attachments_json) "
            "VALUES (?, 'user', 'hello', ?)",
            (session_id, json.dumps(snapshots)),
        )
        conn.commit()
    finally:
        conn.close()


def _text_batch(service: AttachmentService, name: str, data: bytes) -> str:
    return service.parse_inputs(
        [AttachmentInput(filename=name, relative_path=name, data=data)]
    ).batch_id


def test_service_reports_whole_directory_size(tmp_path: Path) -> None:
    service = AttachmentService(IngestionConfig(root=tmp_path / "attachment_store"))
    batch_id = _text_batch(service, "note.txt", b"hello-cache")
    listed = service.list_stored_batches()

    assert len(listed) == 1
    assert listed[0]["batch_id"] == batch_id
    assert listed[0]["size_bytes"] > len(b"hello-cache")


def test_cache_groups_shared_batches_and_deduplicates_total(
    cache_client: Tuple[TestClient, AttachmentService, Any],
) -> None:
    client, service, module = cache_client
    shared_id = _text_batch(service, "shared.txt", b"shared")
    solo_id = _text_batch(service, "solo.txt", b"solo")
    _insert_message(module, "session-a", [shared_id, solo_id], title="[CHAT] 肺部CT分析")
    _insert_message(module, "session-b", [shared_id], title="[CHAT] 复查讨论")

    response = client.get("/attachments/cache")
    assert response.status_code == 200
    body = response.json()
    assert body["batch_count"] == 2
    assert body["session_count"] == 2
    titles = {item["session_id"]: item.get("title") for item in body["sessions"]}
    assert titles["session-a"] == "[CHAT] 肺部CT分析"
    assert titles["session-b"] == "[CHAT] 复查讨论"
    displayed = [
        batch
        for session in body["sessions"]
        for batch in session["batches"]
    ]
    assert sum(batch["batch_id"] == shared_id for batch in displayed) == 2
    assert body["total_bytes"] == sum(
        {batch["batch_id"]: batch["size_bytes"] for batch in displayed}.values()
    )
    shared = next(batch for batch in displayed if batch["batch_id"] == shared_id)
    assert set(shared["referenced_session_ids"]) == {"session-a", "session-b"}


def test_cache_scan_deletes_unreferenced_batches(
    cache_client: Tuple[TestClient, AttachmentService, Any],
) -> None:
    client, service, module = cache_client
    orphan_id = _text_batch(service, "orphan.txt", b"orphan")
    kept_id = _text_batch(service, "kept.txt", b"kept")
    _insert_message(module, "session-kept", [kept_id])

    body = client.get("/attachments/cache").json()
    assert body["orphans_deleted"]["deleted_count"] == 1
    assert not (service.root / orphan_id).exists()
    assert (service.root / kept_id).exists()
    assert body["batch_count"] == 1


def test_cache_scan_protects_recent_unreferenced_batches(
    cache_client: Tuple[TestClient, AttachmentService, Any],
) -> None:
    client, service, module = cache_client
    module.ATTACHMENT_ORPHAN_GRACE_SEC = 600
    orphan_id = _text_batch(service, "fresh.txt", b"fresh")

    body = client.get("/attachments/cache").json()
    assert body["protected_orphan_count"] == 1
    assert body["batch_count"] == 1
    assert body["sessions"] == []
    assert (service.root / orphan_id).exists()


def test_delete_removes_disk_and_tombstones_all_message_refs(
    cache_client: Tuple[TestClient, AttachmentService, Any],
) -> None:
    client, service, module = cache_client
    shared_id = _text_batch(service, "shared.txt", b"shared")
    kept_id = _text_batch(service, "kept.txt", b"kept")
    _insert_message(module, "session-a", [shared_id, kept_id])
    _insert_message(module, "session-b", [shared_id])

    response = client.post(
        "/attachments/cache/delete",
        json={"batch_ids": [shared_id]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["deleted_count"] == 1
    assert body["messages_updated"] == 2
    assert set(body["shared_batches"][0]["referenced_session_ids"]) == {
        "session-a",
        "session-b",
    }
    assert not (service.root / shared_id).exists()
    assert (service.root / kept_id).exists()

    conn = module._db_connect()
    try:
        rows = conn.execute(
            "SELECT session_id, attachments_json FROM messages ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    payloads = {session_id: json.loads(raw) for session_id, raw in rows}
    assert payloads["session-a"][0] == {
        "batch_id": shared_id,
        "cache_deleted": True,
    }
    assert payloads["session-a"][1]["batch_id"] == kept_id
    assert payloads["session-b"][0]["cache_deleted"] is True


def test_delete_rejects_invalid_batch_id(
    cache_client: Tuple[TestClient, AttachmentService, Any],
) -> None:
    client, _, _ = cache_client
    response = client.post(
        "/attachments/cache/delete",
        json={"batch_ids": ["../../outside"]},
    )
    assert response.status_code == 400
