from pydantic import BaseModel, ConfigDict, Field

from app.models.page_media import MediaKind, Page


class PageMediaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    page: Page
    kind: MediaKind
    url: str
    title: str | None
    sort_order: int


class PageMediaList(BaseModel):
    page: Page
    # True when this page has no media of its own and the "general" media is returned.
    fallback: bool
    items: list[PageMediaRead]


class PageMediaUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=100)
    sort_order: int | None = None
    is_active: bool | None = None
