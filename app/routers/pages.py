from typing import Annotated

from fastapi import APIRouter, Depends, Form, Response, UploadFile, status

from app.deps import DbSession, require_roles
from app.models.page_media import Page
from app.models.user import Role
from app.schemas.page_media import PageMediaList, PageMediaRead, PageMediaUpdate
from app.services import page_media

# Public: the app calls these to know which photos/videos to show.
router = APIRouter(prefix="/pages", tags=["page media"])


@router.get("", response_model=dict[Page, list[PageMediaRead]])
def all_page_media(db: DbSession):
    """Everything at once, grouped by page. Handy to load when the app starts."""
    return page_media.list_all(db)


@router.get("/{page}/media", response_model=PageMediaList)
def media_for_page(page: Page, db: DbSession):
    """Media for one page. If the page has none, the `general` media is returned
    with `fallback: true`."""
    items, fallback = page_media.list_for_page(db, page)
    return PageMediaList(page=page, fallback=fallback, items=items)


# Admin: manage page media from the API instead of the folders.
admin_router = APIRouter(
    prefix="/admin/pages",
    tags=["admin: page media"],
    dependencies=[Depends(require_roles(Role.admin))],
)


@admin_router.post(
    "/{page}/media", response_model=PageMediaRead, status_code=status.HTTP_201_CREATED
)
def upload_page_media(
    page: Page,
    file: UploadFile,
    db: DbSession,
    title: Annotated[str | None, Form(max_length=100)] = None,
    sort_order: Annotated[int, Form()] = 0,
):
    return page_media.add_upload(db, page, file, title, sort_order)


@admin_router.patch("/media/{media_id}", response_model=PageMediaRead)
def update_page_media(media_id: int, data: PageMediaUpdate, db: DbSession):
    return page_media.update(db, page_media.get_or_404(db, media_id), data)


@admin_router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_page_media(media_id: int, db: DbSession):
    page_media.delete(db, page_media.get_or_404(db, media_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
