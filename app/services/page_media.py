"""Photos and videos shown on each app page.

Files live in MEDIA_DIR/pages/<page>/ (e.g. media/pages/home/1-front-page.mp4).
`sync_from_folders` registers whatever is in those folders, so adding media can be
as simple as dropping a file into the right folder and running:

    python -m app.cli sync-page-media
"""

from dataclasses import dataclass, field
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.page_media import MediaKind, Page, PageMedia
from app.schemas.page_media import PageMediaUpdate
from app.services import storage

FALLBACK_PAGE = Page.general
NO_FALLBACK = {Page.branding, Page.general}

EXTENSION_KIND = {
    ".jpg": MediaKind.image,
    ".jpeg": MediaKind.image,
    ".png": MediaKind.image,
    ".webp": MediaKind.image,
    ".mp4": MediaKind.video,
    ".webm": MediaKind.video,
}

_MB = 1024 * 1024


def _pages_url_prefix() -> str:
    return f"{settings.media_url}/pages/"


def _active(page: Page):
    return (
        select(PageMedia)
        .where(PageMedia.page == page, PageMedia.is_active)
        .order_by(PageMedia.sort_order, PageMedia.id)
    )


def list_for_page(db: Session, page: Page) -> tuple[list[PageMedia], bool]:
    """Returns (items, fallback_used)."""
    items = list(db.scalars(_active(page)))
    if not items and page not in NO_FALLBACK:
        return list(db.scalars(_active(FALLBACK_PAGE))), True
    return items, False


def list_all(db: Session) -> dict[Page, list[PageMedia]]:
    result: dict[Page, list[PageMedia]] = {p: [] for p in Page}
    rows = db.scalars(
        select(PageMedia)
        .where(PageMedia.is_active)
        .order_by(PageMedia.page, PageMedia.sort_order, PageMedia.id)
    )
    for row in rows:
        result[row.page].append(row)
    return result


def get_or_404(db: Session, media_id: int) -> PageMedia:
    item = db.get(PageMedia, media_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media not found")
    return item


def add_upload(
    db: Session, page: Page, file: UploadFile, title: str | None, sort_order: int
) -> PageMedia:
    is_video = file.content_type in storage.VIDEO_TYPES
    max_mb = settings.max_video_mb if is_video else settings.max_page_image_mb
    url = storage.save_upload(
        file,
        folder=f"pages/{page.value}",
        allowed_types=storage.IMAGE_TYPES | storage.VIDEO_TYPES,
        max_bytes=max_mb * _MB,
    )
    item = PageMedia(
        page=page,
        kind=MediaKind.video if is_video else MediaKind.image,
        url=url,
        title=title,
        sort_order=sort_order,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update(db: Session, item: PageMedia, data: PageMediaUpdate) -> PageMedia:
    for name, value in data.model_dump(exclude_unset=True).items():
        if name in ("sort_order", "is_active") and value is None:
            continue
        setattr(item, name, value)
    db.commit()
    db.refresh(item)
    return item


def delete(db: Session, item: PageMedia) -> None:
    url = item.url
    db.delete(item)
    db.commit()
    storage.delete_media(url)


@dataclass
class SyncReport:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _title_from(stem: str) -> str:
    words = stem.replace("-", " ").replace("_", " ").split()
    # drop an ordering prefix like "1-front-page" -> "Front page"
    if words and words[0].isdigit():
        words = words[1:]
    return " ".join(words).capitalize()[:100] or stem[:100]


def sync_from_folders(db: Session) -> SyncReport:
    """Makes the database match media/pages/<page>/: adds new files, removes rows whose file is gone.
    New files are ordered by file name (prefix with 1-, 2-, ... to control order)."""
    report = SyncReport()
    root = settings.media_dir / "pages"
    root.mkdir(parents=True, exist_ok=True)
    prefix = _pages_url_prefix()

    # Remove rows whose file no longer exists.
    for item in db.scalars(select(PageMedia)).all():
        if not storage.media_file_exists(item.url):
            report.removed.append(item.url)
            db.delete(item)
    db.flush()

    known = set(db.scalars(select(PageMedia.url)))

    for page_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            page = Page(page_dir.name)
        except ValueError:
            valid = ", ".join(p.value for p in Page)
            report.skipped.append(f"{page_dir.name}/ (unknown page; use one of: {valid})")
            continue

        next_order = (
            db.scalar(select(func.max(PageMedia.sort_order)).where(PageMedia.page == page))
        )
        next_order = 0 if next_order is None else next_order + 1

        for f in sorted(p for p in page_dir.iterdir() if p.is_file()):
            kind = EXTENSION_KIND.get(f.suffix.lower())
            if kind is None:
                report.skipped.append(f"{page.value}/{f.name} (unsupported file type)")
                continue
            url = f"{prefix}{page.value}/{quote(f.name)}"
            if url in known:
                continue
            db.add(
                PageMedia(
                    page=page, kind=kind, url=url, title=_title_from(f.stem), sort_order=next_order
                )
            )
            next_order += 1
            known.add(url)
            report.added.append(url)

    db.commit()
    return report
