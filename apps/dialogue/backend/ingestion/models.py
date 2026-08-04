"""Dialogue 多源附件摄取的数据模型。

模型只依赖标准库，manifest 中允许保存受控预览的内部引用，但对外序列化时
不会暴露任何服务器绝对路径。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class AttachmentInput:
    """供单元测试和非 HTTP 调用使用的内存附件。"""

    filename: str
    relative_path: str
    data: bytes


@dataclass
class ParseOutcome:
    """单文件解析器的统一输出。"""

    kind: str
    subtype: str
    status: str
    summary: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    included: bool = True
    preview_kind: Optional[str] = None
    preview_ref: Optional[str] = None
    model_image_refs: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.warnings = list(self.warnings)
        self.model_image_refs, rejected = _validated_model_image_refs(
            self.model_image_refs
        )
        if rejected:
            self.warnings.append(
                f"解析器返回了 {rejected} 个非法模型图引用，已忽略"
            )


@dataclass
class Artifact:
    artifact_id: str
    filename: str
    relative_path: str
    kind: str
    subtype: str
    status: str
    included: bool
    byte_size: int
    summary: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    preview_kind: Optional[str] = None
    preview_ref: Optional[str] = None
    model_image_refs: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.warnings = list(self.warnings)
        self.model_image_refs, rejected = _validated_model_image_refs(
            self.model_image_refs
        )
        if rejected:
            self.warnings.append(
                f"manifest 含 {rejected} 个模型图引用非法（derived/ 外或格式错误），已忽略"
            )

    def to_public_dict(self, batch_id: str) -> Dict[str, Any]:
        preview_url = None
        if self.preview_kind and self.preview_ref:
            preview_url = f"/attachments/{batch_id}/preview/{self.artifact_id}"
        return {
            "artifact_id": self.artifact_id,
            "filename": self.filename,
            "relative_path": self.relative_path,
            "kind": self.kind,
            "subtype": self.subtype,
            "status": self.status,
            "included": self.included,
            "byte_size": self.byte_size,
            "summary": self.summary,
            "metadata": self.metadata,
            "warnings": self.warnings,
            "preview_kind": self.preview_kind,
            "preview_url": preview_url,
            "model_image_count": len(self.model_image_refs),
            "preview_frame_count": self.preview_frame_count(),
        }

    def preview_frame_count(self) -> int:
        """公开可切换预览帧/页数量估计（实际以预览接口返回为准）。"""

        if self.preview_kind != "image" or not self.preview_ref:
            return 0
        if self.model_image_refs:
            return len(self.model_image_refs)
        rendered_pages = self.metadata.get("rendered_preview_pages")
        if isinstance(rendered_pages, int) and rendered_pages > 0:
            return rendered_pages
        selected_frames = self.metadata.get("selected_frames")
        if isinstance(selected_frames, int) and selected_frames > 0:
            return selected_frames
        return 1


    def to_manifest_dict(self, batch_id: str) -> Dict[str, Any]:
        body = self.to_public_dict(batch_id)
        body["_preview"] = {
            "kind": self.preview_kind,
            "ref": self.preview_ref,
        }
        body["_model_image_refs"] = list(self.model_image_refs)
        return body

    @classmethod
    def from_manifest_dict(cls, body: Dict[str, Any]) -> "Artifact":
        preview = body.get("_preview") if isinstance(body.get("_preview"), dict) else {}
        model_image_refs = body.get("_model_image_refs")
        if not isinstance(model_image_refs, list):
            model_image_refs = []
        return cls(
            artifact_id=str(body.get("artifact_id") or ""),
            filename=str(body.get("filename") or ""),
            relative_path=str(body.get("relative_path") or ""),
            kind=str(body.get("kind") or "unknown"),
            subtype=str(body.get("subtype") or "unknown"),
            status=str(body.get("status") or "failed"),
            included=bool(body.get("included")),
            byte_size=int(body.get("byte_size") or 0),
            summary=str(body.get("summary") or ""),
            metadata=dict(body.get("metadata") or {}),
            warnings=[str(item) for item in (body.get("warnings") or [])],
            preview_kind=preview.get("kind"),
            preview_ref=preview.get("ref"),
            model_image_refs=[
                item for item in model_image_refs if isinstance(item, str)
            ],
        )


@dataclass
class BatchManifest:
    batch_id: str
    created_at: str
    artifacts: List[Artifact]
    summary_text: str
    warnings: List[str] = field(default_factory=list)
    schema_version: int = 2

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "artifacts": [item.to_public_dict(self.batch_id) for item in self.artifacts],
            "summary_text": self.summary_text,
            "warnings": self.warnings,
        }

    def to_manifest_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "batch_id": self.batch_id,
            "created_at": self.created_at,
            "artifacts": [item.to_manifest_dict(self.batch_id) for item in self.artifacts],
            "summary_text": self.summary_text,
            "warnings": self.warnings,
        }

    @classmethod
    def from_manifest_dict(cls, body: Dict[str, Any]) -> "BatchManifest":
        artifacts_raw = body.get("artifacts")
        if not isinstance(artifacts_raw, list):
            raise ValueError("manifest.artifacts 必须是数组")
        return cls(
            batch_id=str(body.get("batch_id") or ""),
            created_at=str(body.get("created_at") or ""),
            artifacts=[
                Artifact.from_manifest_dict(item)
                for item in artifacts_raw
                if isinstance(item, dict)
            ],
            summary_text=str(body.get("summary_text") or ""),
            warnings=[str(item) for item in (body.get("warnings") or [])],
            schema_version=int(body.get("schema_version") or 1),
        )


def _validated_model_image_refs(values: Any) -> Tuple[List[str], int]:
    if not isinstance(values, (list, tuple)):
        return [], 1 if values else 0
    valid: List[str] = []
    rejected = 0
    for value in values:
        if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
            rejected += 1
            continue
        parts = value.split("/")
        if (
            len(parts) < 2
            or parts[0] != "derived"
            or any(part in {"", ".", ".."} for part in parts)
        ):
            rejected += 1
            continue
        normalized = PurePosixPath(*parts).as_posix()
        if normalized not in valid:
            valid.append(normalized)
    return valid, rejected
