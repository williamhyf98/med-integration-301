"""Dialogue 独立多源附件摄取包。"""

from .models import Artifact, AttachmentInput, BatchManifest, ParseOutcome
from .service import (
    ATTACHMENT_CONTEXT_HEADER,
    ATTACHMENT_SAFETY_NOTICE,
    AttachmentError,
    AttachmentLimitError,
    AttachmentNotFoundError,
    AttachmentService,
    AttachmentValidationError,
    IngestionConfig,
    PreviewResource,
    build_attachment_summary,
    normalize_relative_path,
)

__all__ = [
    "ATTACHMENT_CONTEXT_HEADER",
    "ATTACHMENT_SAFETY_NOTICE",
    "Artifact",
    "AttachmentError",
    "AttachmentInput",
    "AttachmentLimitError",
    "AttachmentNotFoundError",
    "AttachmentService",
    "AttachmentValidationError",
    "BatchManifest",
    "IngestionConfig",
    "ParseOutcome",
    "PreviewResource",
    "build_attachment_summary",
    "normalize_relative_path",
]
