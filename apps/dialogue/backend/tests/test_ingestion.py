from __future__ import annotations

import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ingestion import (  # noqa: E402
    ATTACHMENT_CONTEXT_HEADER,
    ATTACHMENT_SAFETY_NOTICE,
    AttachmentInput,
    AttachmentLimitError,
    AttachmentNotFoundError,
    AttachmentService,
    AttachmentValidationError,
    IngestionConfig,
)


def _service(tmp_path: Path, **overrides) -> AttachmentService:
    values = {"root": tmp_path / "attachment_store", **overrides}
    return AttachmentService(IngestionConfig(**values))


def _synthetic_dicom_bytes(
    *,
    frame_count: int = 1,
    monochrome1: bool = False,
    color: bool = False,
) -> bytes:
    np = pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    pydicom = pytest.importorskip("pydicom")
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

    rows, columns = 16, 20
    if color:
        x = np.tile(np.arange(columns, dtype=np.uint8), (rows, 1))
        y = np.tile(np.arange(rows, dtype=np.uint8)[:, None], (1, columns))
        base = np.stack([x * 10, y * 12, np.full_like(x, 80)], axis=-1)
        if frame_count > 1:
            pixels = np.stack(
                [np.roll(base, shift=index, axis=1) for index in range(frame_count)]
            )
        else:
            pixels = base
    else:
        base = np.arange(rows * columns, dtype=np.uint16).reshape(rows, columns)
        if frame_count > 1:
            pixels = np.stack([base + index * 100 for index in range(frame_count)])
        else:
            pixels = base

    sop_instance_uid = generate_uid()
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    file_meta.MediaStorageSOPInstanceUID = sop_instance_uid
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    file_meta.ImplementationClassUID = generate_uid()

    dataset = FileDataset(
        None,
        {},
        file_meta=file_meta,
        preamble=b"\0" * 128,
    )
    dataset.SOPClassUID = SecondaryCaptureImageStorage
    dataset.SOPInstanceUID = sop_instance_uid
    dataset.StudyInstanceUID = generate_uid()
    dataset.SeriesInstanceUID = generate_uid()
    dataset.Modality = "CT"
    dataset.SeriesDescription = "Synthetic test series"
    dataset.Rows = rows
    dataset.Columns = columns
    dataset.SamplesPerPixel = 3 if color else 1
    dataset.PhotometricInterpretation = (
        "RGB" if color else ("MONOCHROME1" if monochrome1 else "MONOCHROME2")
    )
    if color:
        dataset.PlanarConfiguration = 0
    dataset.BitsAllocated = 8 if color else 16
    dataset.BitsStored = 8 if color else 16
    dataset.HighBit = 7 if color else 15
    dataset.PixelRepresentation = 0
    if frame_count > 1:
        dataset.NumberOfFrames = str(frame_count)
    dataset.PixelData = np.asarray(
        pixels,
        dtype=np.uint8 if color else "<u2",
    ).tobytes()

    buffer = io.BytesIO()
    dataset.save_as(buffer, write_like_original=False)
    assert pydicom.dcmread(io.BytesIO(buffer.getvalue())).Modality == "CT"
    return buffer.getvalue()


def test_text_and_json_are_parsed_independently(tmp_path: Path) -> None:
    service = _service(tmp_path)
    manifest = service.parse_inputs(
        [
            AttachmentInput(
                filename="note.md",
                relative_path="records/note.md",
                data="# 主诉\n胸痛两小时".encode(),
            ),
            AttachmentInput(
                filename="report.xml1",
                relative_path="records/report.xml1",
                data=json.dumps(
                    {"检查所见": "右下肺斑片影", "诊断结论": "考虑感染"},
                    ensure_ascii=False,
                ).encode(),
            ),
        ]
    )

    assert len(manifest.artifacts) == 2
    assert [item.status for item in manifest.artifacts] == ["ready", "ready"]
    assert manifest.artifacts[0].subtype == "markdown"
    assert manifest.artifacts[1].subtype == "json_xml1"
    assert "胸痛两小时" in manifest.artifacts[0].summary
    assert "右下肺斑片影" in manifest.artifacts[1].summary
    assert len(manifest.artifacts[0].metadata["sha256"]) == 64
    assert manifest.artifacts[0].preview_ref.startswith("derived/")


def test_cda_and_aecg_xml_are_recognized(tmp_path: Path) -> None:
    service = _service(tmp_path)
    cda = b"""<ClinicalDocument xmlns="urn:hl7-org:v3">
      <title>Discharge summary</title>
      <component><structuredBody><component><section>
        <title>Diagnosis</title><text>Pneumonia</text>
      </section></component></structuredBody></component>
    </ClinicalDocument>"""
    aecg = b"""<AnnotatedECG xmlns="urn:hl7-org:v3"><component><sequence>
      <code code="MDC_ECG_LEAD_I"/><increment value="0.002" unit="s"/>
      <value><digits>0 1 0</digits></value>
    </sequence></component><width value="10" unit="s"/></AnnotatedECG>"""
    manifest = service.parse_inputs(
        [
            AttachmentInput(filename="summary.cda", relative_path="summary.cda", data=cda),
            AttachmentInput(filename="wave.xml", relative_path="wave.xml", data=aecg),
        ]
    )
    assert manifest.artifacts[0].subtype == "cda_xml"
    assert "Pneumonia" in manifest.artifacts[0].summary
    assert manifest.artifacts[1].subtype == "aecg_xml"
    assert manifest.artifacts[1].metadata["sampling_rate_hz"] == 500.0
    assert manifest.artifacts[1].status in {"ready", "degraded"}


@pytest.mark.parametrize(
    "relative_path",
    [
        "../secret.txt",
        "records/../../secret.txt",
        "/tmp/secret.txt",
        "C:/temp/secret.txt",
        r"records\..\secret.txt",
    ],
)
def test_path_traversal_is_rejected(tmp_path: Path, relative_path: str) -> None:
    service = _service(tmp_path)
    with pytest.raises(AttachmentValidationError):
        service.parse_inputs(
            [AttachmentInput(filename="secret.txt", relative_path=relative_path, data=b"x")]
        )


def test_file_size_batch_size_and_file_count_limits(tmp_path: Path) -> None:
    one_file_service = _service(tmp_path / "single", max_file_bytes=4)
    with pytest.raises(AttachmentLimitError):
        one_file_service.parse_inputs(
            [AttachmentInput(filename="large.txt", relative_path="large.txt", data=b"12345")]
        )

    batch_service = _service(
        tmp_path / "batch",
        max_file_bytes=10,
        max_batch_bytes=12,
    )
    with pytest.raises(AttachmentLimitError):
        batch_service.parse_inputs(
            [
                AttachmentInput(filename="a.txt", relative_path="a.txt", data=b"1234567"),
                AttachmentInput(filename="b.txt", relative_path="b.txt", data=b"1234567"),
            ]
        )

    count_service = _service(tmp_path / "count", max_files=1)
    with pytest.raises(AttachmentLimitError):
        count_service.parse_inputs(
            [
                AttachmentInput(filename="a.txt", relative_path="a.txt", data=b"a"),
                AttachmentInput(filename="b.txt", relative_path="b.txt", data=b"b"),
            ]
        )


def test_manifest_round_trip_and_controlled_text_preview(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="note.txt",
                relative_path="folder/note.txt",
                data="患者无药物过敏史".encode(),
            )
        ]
    )
    loaded = service.load_manifest(created.batch_id)
    assert loaded.to_public_dict() == created.to_public_dict()

    public_body = loaded.to_public_dict()
    assert set(public_body) == {"batch_id", "artifacts", "summary_text", "warnings"}
    assert set(public_body["artifacts"][0]) == {
        "artifact_id",
        "filename",
        "relative_path",
        "kind",
        "subtype",
        "status",
        "included",
        "byte_size",
        "summary",
        "metadata",
        "warnings",
        "preview_kind",
        "preview_url",
        "model_image_count",
        "preview_frame_count",
    }
    assert "_preview" not in public_body["artifacts"][0]
    assert "_model_image_refs" not in public_body["artifacts"][0]
    assert str(service.root) not in json.dumps(public_body, ensure_ascii=False)
    preview = service.get_preview(created.batch_id, created.artifacts[0].artifact_id)
    assert preview.kind == "text"
    assert "无药物过敏史" in (preview.text or "")

    manifest_path = service.root / created.batch_id / "manifest.json"
    manifest_body = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_body["artifacts"][0]["_preview"]["ref"] = "../outside.txt"
    manifest_path.write_text(json.dumps(manifest_body), encoding="utf-8")
    with pytest.raises(AttachmentNotFoundError):
        service.get_preview(created.batch_id, created.artifacts[0].artifact_id)


def test_invalid_json_degrades_without_aborting_batch(tmp_path: Path) -> None:
    service = _service(tmp_path)
    manifest = service.parse_inputs(
        [
            AttachmentInput(
                filename="broken.json",
                relative_path="broken.json",
                data=b'{"missing": ',
            ),
            AttachmentInput(
                filename="ok.txt",
                relative_path="ok.txt",
                data="其余附件仍应成功".encode(),
            ),
        ]
    )
    assert manifest.artifacts[0].status == "degraded"
    assert manifest.artifacts[1].status == "ready"
    assert "JSON 解析失败" in manifest.artifacts[0].summary


def test_secondary_ecg_extensions_degrade_without_aborting_batch(tmp_path: Path) -> None:
    service = _service(tmp_path)
    manifest = service.parse_inputs(
        [
            AttachmentInput(
                filename="annotation.atr",
                relative_path="ecg/annotation.atr",
                data=b"\x00\x01\x02",
            ),
            AttachmentInput(
                filename="note.txt",
                relative_path="records/note.txt",
                data="其余资料仍应解析".encode(),
            ),
        ]
    )
    assert manifest.artifacts[0].kind == "ecg"
    assert manifest.artifacts[0].status == "degraded"
    assert manifest.artifacts[0].included is False
    assert manifest.artifacts[1].status == "ready"


def test_chat_summary_comes_from_manifest_and_is_capped(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="long.txt",
                relative_path="long.txt",
                data=("检查结果：" + "异常" * 500).encode(),
            )
        ]
    )
    context, snapshots, warnings = service.build_chat_context(
        [created.batch_id],
        max_chars=240,
    )
    assert context.startswith(ATTACHMENT_CONTEXT_HEADER)
    assert ATTACHMENT_SAFETY_NOTICE in context
    assert len(context) <= 240
    assert snapshots[0]["batch_id"] == created.batch_id
    assert any("截断" in warning for warning in warnings)


def test_single_frame_dicom_generates_model_image_without_public_ref(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="single.dcm",
                relative_path="dicom/single.dcm",
                data=_synthetic_dicom_bytes(monochrome1=True),
            )
        ]
    )

    artifact = created.artifacts[0]
    assert artifact.kind == "dicom"
    assert artifact.status == "ready"
    assert artifact.metadata["total_frames"] == 1
    assert artifact.metadata["selected_frames"] == 1
    assert artifact.metadata["selected_indices"] == [0]
    assert len(artifact.model_image_refs) == 1
    assert artifact.preview_ref == artifact.model_image_refs[0]

    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 1
    assert model_paths[0].suffix == ".png"
    assert model_paths[0].is_file()
    assert not warnings

    public_body = created.to_public_dict()
    public_artifact = public_body["artifacts"][0]
    assert public_artifact["model_image_count"] == 1
    assert "_model_image_refs" not in public_artifact
    assert "derived/" not in json.dumps(public_body, ensure_ascii=False)

    manifest_body = json.loads(
        (service.root / created.batch_id / "manifest.json").read_text(encoding="utf-8")
    )
    refs = manifest_body["artifacts"][0]["_model_image_refs"]
    assert refs == artifact.model_image_refs
    assert all(ref.startswith("derived/") for ref in refs)


def test_multiframe_dicom_is_uniformly_sampled_with_explicit_warnings(tmp_path: Path) -> None:
    service = _service(tmp_path, max_dicom_frames_per_file=4)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="multi.dcm",
                relative_path="dicom/multi.dcm",
                data=_synthetic_dicom_bytes(frame_count=10),
            )
        ]
    )

    artifact = created.artifacts[0]
    assert artifact.status == "ready"
    assert artifact.metadata["total_frames"] == 10
    assert artifact.metadata["selected_frames"] == 4
    assert artifact.metadata["selected_indices"] == [0, 3, 6, 9]
    assert len(artifact.model_image_refs) == 4
    assert any(
        "total_frames=10" in warning
        and "selected_frames=4" in warning
        and "selected_indices=[0, 3, 6, 9]" in warning
        for warning in artifact.warnings
    )
    assert any("multi.dcm" in warning and "total_frames=10" in warning for warning in created.warnings)

    _, _, chat_warnings = service.build_chat_context([created.batch_id])
    assert any("total_frames=10" in warning for warning in chat_warnings)
    model_paths, _ = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 4
    assert all(path.is_file() for path in model_paths)


def test_multiframe_preview_supports_frame_index(tmp_path: Path) -> None:
    service = _service(tmp_path, max_dicom_frames_per_file=4)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="multi.dcm",
                relative_path="dicom/multi.dcm",
                data=_synthetic_dicom_bytes(frame_count=10),
            )
        ]
    )
    artifact = created.artifacts[0]
    assert artifact.to_public_dict(created.batch_id)["preview_frame_count"] == 4

    first = service.get_preview(created.batch_id, artifact.artifact_id, frame_index=0)
    last = service.get_preview(created.batch_id, artifact.artifact_id, frame_index=3)
    assert first.kind == "image"
    assert first.frame_index == 0
    assert first.frame_count == 4
    assert first.path is not None and first.path.is_file()
    assert last.frame_index == 3
    assert last.frame_count == 4
    assert last.path != first.path
    assert last.path is not None and last.path.is_file()

    with pytest.raises(AttachmentValidationError):
        service.get_preview(created.batch_id, artifact.artifact_id, frame_index=4)
    with pytest.raises(AttachmentValidationError):
        service.get_preview(created.batch_id, artifact.artifact_id, frame_index=-1)


def test_pdf_page_preview_discovers_derived_pages(tmp_path: Path) -> None:
    from datetime import datetime, timezone

    from ingestion.models import Artifact, BatchManifest

    pil_image = pytest.importorskip("PIL.Image")
    service = _service(tmp_path)
    batch_id = "batch_" + ("a" * 24)
    artifact_id = "art_" + ("b" * 16)
    batch_dir = service.root / batch_id
    derived = batch_dir / "derived"
    derived.mkdir(parents=True)
    for index in range(3):
        path = derived / f"{artifact_id}_page_{index:03d}.png"
        pil_image.new("RGB", (8, 8), color=(index * 40, 80, 120)).save(path)
    contact = derived / f"{artifact_id}_pdf_preview.png"
    pil_image.new("RGB", (8, 8), color=(200, 200, 200)).save(contact)

    artifact = Artifact(
        artifact_id=artifact_id,
        filename="scan.pdf",
        relative_path="originals/scan.pdf",
        kind="document",
        subtype="pdf_scanned",
        status="ready",
        included=True,
        byte_size=12,
        summary="scanned pdf",
        metadata={"rendered_preview_pages": 3},
        warnings=[],
        preview_kind="image",
        preview_ref=f"derived/{contact.name}",
        model_image_refs=[],
    )
    manifest = BatchManifest(
        batch_id=batch_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        artifacts=[artifact],
        summary_text="",
        warnings=[],
    )
    (batch_dir / "manifest.json").write_text(
        json.dumps(manifest.to_manifest_dict(), ensure_ascii=False),
        encoding="utf-8",
    )

    preview0 = service.get_preview(batch_id, artifact_id, frame_index=0)
    preview2 = service.get_preview(batch_id, artifact_id, frame_index=2)
    assert preview0.frame_count == 3
    assert preview0.path is not None and preview0.path.name.endswith("_page_000.png")
    assert preview2.path is not None and preview2.path.name.endswith("_page_002.png")
    assert artifact.to_public_dict(batch_id)["preview_frame_count"] == 3


def test_multiframe_color_dicom_outputs_rgb_pngs(tmp_path: Path) -> None:
    pil_image = pytest.importorskip("PIL.Image")
    service = _service(tmp_path, max_dicom_frames_per_file=8)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="color.dcm",
                relative_path="dicom/color.dcm",
                data=_synthetic_dicom_bytes(frame_count=2, color=True),
            )
        ]
    )

    artifact = created.artifacts[0]
    assert artifact.status == "ready"
    assert artifact.metadata["total_frames"] == 2
    assert artifact.metadata["selected_indices"] == [0, 1]
    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 2
    assert not warnings
    with pil_image.open(model_paths[0]) as rendered:
        assert rendered.mode == "RGB"
        assert rendered.size == (20, 16)


def test_collect_model_images_includes_every_dicom_file(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="first.dcm",
                relative_path="series/first.dcm",
                data=_synthetic_dicom_bytes(),
            ),
            AttachmentInput(
                filename="second.dcm",
                relative_path="series/second.dcm",
                data=_synthetic_dicom_bytes(monochrome1=True),
            ),
        ]
    )

    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 2
    assert len({path.name for path in model_paths}) == 2
    assert not warnings
    assert [item.to_public_dict(created.batch_id)["model_image_count"] for item in created.artifacts] == [1, 1]


def test_collect_model_images_applies_total_chat_budget(tmp_path: Path) -> None:
    service = _service(
        tmp_path,
        max_dicom_frames_per_file=3,
        max_dicom_model_images=4,
    )
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="first.dcm",
                relative_path="series/first.dcm",
                data=_synthetic_dicom_bytes(frame_count=3),
            ),
            AttachmentInput(
                filename="second.dcm",
                relative_path="series/second.dcm",
                data=_synthetic_dicom_bytes(frame_count=3),
            ),
        ]
    )

    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 4
    assert any(
        "available_images=6" in warning
        and "selected_images=4" in warning
        and "max_dicom_model_images=4" in warning
        for warning in warnings
    )


def test_collect_model_images_rejects_tampered_private_ref(tmp_path: Path) -> None:
    service = _service(tmp_path)
    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="single.dcm",
                relative_path="single.dcm",
                data=_synthetic_dicom_bytes(),
            )
        ]
    )
    manifest_path = service.root / created.batch_id / "manifest.json"
    manifest_body = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_body["artifacts"][0]["_model_image_refs"] = ["../../outside.png"]
    manifest_path.write_text(json.dumps(manifest_body), encoding="utf-8")

    loaded = service.load_manifest(created.batch_id)
    assert loaded.artifacts[0].model_image_refs == []
    assert loaded.to_public_dict()["artifacts"][0]["model_image_count"] == 0
    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert model_paths == []
    assert any("引用非法" in warning for warning in warnings)


def test_dicom_limits_are_loaded_from_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_ROOT", str(tmp_path / "store"))
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_DICOM_FRAMES_PER_FILE", "5")
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_MAX_DICOM_IMAGES", "17")
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_MAX_IMAGE_LONG_SIDE", "1024")
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_MAX_HISTORY_IMAGES", "2")
    config = IngestionConfig.from_env(backend_dir=tmp_path)
    assert config.max_dicom_frames_per_file == 5
    assert config.max_dicom_model_images == 17
    assert config.max_image_long_side == 1024
    assert config.max_history_images == 2


def test_history_images_env_allows_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_ROOT", str(tmp_path / "store"))
    monkeypatch.delenv("DIALOGUE_ATTACHMENT_MAX_HISTORY_IMAGES", raising=False)
    config = IngestionConfig.from_env(backend_dir=tmp_path)
    assert config.max_history_images == 0
    monkeypatch.setenv("DIALOGUE_ATTACHMENT_MAX_HISTORY_IMAGES", "0")
    assert IngestionConfig.from_env(backend_dir=tmp_path).max_history_images == 0


def test_runtime_update_changes_dicom_sampling_and_chat_budget(tmp_path: Path) -> None:
    service = _service(tmp_path)
    initial = service.get_runtime_config()

    updated = service.update_runtime_config(
        max_dicom_frames_per_file=4,
        max_dicom_model_images=2,
    )
    assert updated.root == initial.root
    assert updated.max_file_bytes == initial.max_file_bytes
    assert updated.max_dicom_frames_per_file == 4
    assert updated.max_dicom_model_images == 2

    created = service.parse_inputs(
        [
            AttachmentInput(
                filename="first.dcm",
                relative_path="series/first.dcm",
                data=_synthetic_dicom_bytes(frame_count=10),
            ),
            AttachmentInput(
                filename="second.dcm",
                relative_path="series/second.dcm",
                data=_synthetic_dicom_bytes(frame_count=10),
            ),
        ]
    )
    assert [item.metadata["selected_frames"] for item in created.artifacts] == [4, 4]
    assert [item.metadata["selected_indices"] for item in created.artifacts] == [
        [0, 3, 6, 9],
        [0, 3, 6, 9],
    ]

    model_paths, warnings = service.collect_model_images([created.batch_id])
    assert len(model_paths) == 2
    assert any(
        "available_images=8" in warning
        and "selected_images=2" in warning
        and "max_dicom_model_images=2" in warning
        for warning in warnings
    )


def test_runtime_config_snapshot_and_update_are_thread_safe(tmp_path: Path) -> None:
    service = _service(tmp_path)
    first = (1, 1)
    second = (64, 256)
    service.update_runtime_config(
        max_dicom_frames_per_file=first[0],
        max_dicom_model_images=first[1],
    )

    def write_pair(pair: tuple[int, int]) -> bool:
        for _ in range(500):
            service.update_runtime_config(
                max_dicom_frames_per_file=pair[0],
                max_dicom_model_images=pair[1],
            )
        return True

    def read_pairs(_: int) -> bool:
        for _ in range(1_000):
            snapshot = service.get_runtime_config()
            pair = (
                snapshot.max_dicom_frames_per_file,
                snapshot.max_dicom_model_images,
            )
            if pair not in {first, second}:
                return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(write_pair, first),
            pool.submit(write_pair, second),
            *(pool.submit(read_pairs, index) for index in range(6)),
        ]
    assert all(future.result() for future in futures)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("max_dicom_frames_per_file", 0),
        ("max_dicom_frames_per_file", 65),
        ("max_dicom_model_images", 0),
        ("max_dicom_model_images", 257),
        ("max_dicom_model_images", True),
        ("max_image_long_side", 128),
        ("max_image_long_side", 5000),
        ("max_history_images", -1),
        ("max_history_images", 257),
    ],
)
def test_runtime_config_service_rejects_invalid_values(
    tmp_path: Path,
    field_name: str,
    value: object,
) -> None:
    service = _service(tmp_path)
    before = service.get_runtime_config()
    with pytest.raises(AttachmentValidationError):
        service.update_runtime_config(**{field_name: value})
    assert service.get_runtime_config() is before
