import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import HTTPException, UploadFile, status

UPLOADS_DIR = Path(__file__).resolve().parent.parent / "uploads"
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_VIDEO_BYTES = 25 * 1024 * 1024


def _detect_media_kind(data: bytes) -> Optional[tuple[Literal["image", "video"], str]]:
    """Inspect file magic bytes and return (media_type, extension) or None if unsupported."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image", ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image", ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", ".webp"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "video", ".mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "video", ".webm"
    return None


async def save_uploaded_file(
    file: UploadFile,
    subdir: Literal["avatars", "media"],
    *,
    allow_video: bool,
    uploads_root: Optional[Path] = None,
) -> tuple[str, Literal["image", "video"]]:
    """Validate uploaded bytes via magic headers, write safely to disk, and return URL + media_type."""
    max_limit = MAX_VIDEO_BYTES if allow_video else MAX_IMAGE_BYTES
    raw = await file.read(max_limit + 1)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )
    if len(raw) > max_limit:
        limit_mb = max_limit // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Uploaded file exceeds {limit_mb} MB limit",
        )

    detected = _detect_media_kind(raw)
    if detected is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format; upload PNG, JPEG, WEBP, GIF, MP4, or WEBM",
        )

    media_type, ext = detected
    if media_type == "video" and not allow_video:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatars must be an image (PNG, JPEG, WEBP, or GIF)",
        )
    if media_type == "image" and len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Image files must be at most 5 MB",
        )

    root = uploads_root or UPLOADS_DIR
    target_dir = root / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    (target_dir / filename).write_bytes(raw)
    return f"/uploads/{subdir}/{filename}", media_type
