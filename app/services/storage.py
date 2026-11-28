"""Saving uploaded files to MEDIA_DIR and serving them under /media.

Used for profile photos now, and later for the photos and videos of each
app page (home, shop, ...). Swap this module for S3/Cloud storage later
without touching the routers.
"""

from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
VIDEO_TYPES = {"video/mp4": ".mp4", "video/webm": ".webm"}

_CHUNK = 1024 * 1024


def _looks_like(content_type: str, head: bytes) -> bool:
    """Check the file's first bytes, so a renamed non-image can't be uploaded."""
    if content_type == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if content_type == "video/mp4":
        return head[4:8] == b"ftyp"
    if content_type == "video/webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    return False


def save_upload(
    file: UploadFile, folder: str, allowed_types: dict[str, str], max_bytes: int
) -> str:
    """Saves the upload under MEDIA_DIR/<folder>/ and returns its public URL."""
    content_type = file.content_type or ""
    ext = allowed_types.get(content_type)
    if ext is None:
        allowed = ", ".join(allowed_types)
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"File type not allowed. Use: {allowed}"
        )

    target_dir = settings.media_dir / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{uuid4().hex}{ext}"

    size = 0
    try:
        with path.open("wb") as out:
            first = True
            while chunk := file.file.read(_CHUNK):
                if first and not _looks_like(content_type, chunk[:16]):
                    raise HTTPException(
                        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                        "File content doesn't match its type",
                    )
                first = False
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        f"File is larger than {max_bytes // (1024 * 1024)} MB",
                    )
                out.write(chunk)
        if size == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is empty")
    except BaseException:
        path.unlink(missing_ok=True)
        raise

    return f"{settings.media_url}/{folder}/{path.name}"


def path_for_url(url: str | None) -> Path | None:
    """Maps a /media/... URL back to its file inside MEDIA_DIR (None if it isn't one)."""
    prefix = settings.media_url.rstrip("/") + "/"
    if not url or not url.startswith(prefix):
        return None
    root = settings.media_dir.resolve()
    path = (root / unquote(url[len(prefix):])).resolve()
    return path if path.is_relative_to(root) else None


def media_file_exists(url: str | None) -> bool:
    path = path_for_url(url)
    return path is not None and path.is_file()


def delete_media(url: str | None) -> None:
    """Deletes a file previously returned by save_upload. Ignores anything else."""
    path = path_for_url(url)
    if path is not None and path.is_file():
        path.unlink(missing_ok=True)
