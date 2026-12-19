from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from app.security import sanitize_filename

SIGNATURES = {
    ".pdf": [b"%PDF"],
    ".docx": [b"PK"],
    ".xlsx": [b"PK"],
}


class UploadValidationError(ValueError):
    pass


def validate_upload(filename: str, content: bytes, content_type: str | None = None) -> dict[str, str | int]:
    settings = get_settings()
    safe_name = sanitize_filename(filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in settings.allowed_extension_list:
        raise UploadValidationError(
            f"Unsupported file type '{extension or 'unknown'}'. Allowed: {', '.join(settings.allowed_extension_list)}"
        )
    if not content:
        raise UploadValidationError("Uploaded file is empty.")
    if len(content) > settings.max_upload_bytes:
        raise UploadValidationError(
            f"File exceeds the maximum size of {settings.max_upload_mb} MB."
        )
    signatures = SIGNATURES.get(extension, [])
    if signatures and not any(content.startswith(sig) for sig in signatures):
        raise UploadValidationError(
            f"File content does not match the expected {extension} signature."
        )
    return {
        "safe_filename": safe_name,
        "extension": extension,
        "size_bytes": len(content),
        "content_type": content_type or "application/octet-stream",
    }
