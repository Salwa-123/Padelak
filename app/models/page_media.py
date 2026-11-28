import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Page(str, enum.Enum):
    """App screens that can show photos/videos. Folder names in media/pages/ use these."""

    home = "home"
    courts = "courts"
    partners = "partners"
    shop = "shop"
    coaches = "coaches"
    tournaments = "tournaments"
    checkout = "checkout"
    profile = "profile"
    branding = "branding"  # logo etc.
    general = "general"  # shown on any page that has no media of its own


class MediaKind(str, enum.Enum):
    image = "image"
    video = "video"


class PageMedia(Base):
    __tablename__ = "page_media"

    id: Mapped[int] = mapped_column(primary_key=True)
    page: Mapped[Page] = mapped_column(Enum(Page, native_enum=False, length=20), index=True)
    kind: Mapped[MediaKind] = mapped_column(Enum(MediaKind, native_enum=False, length=10))
    url: Mapped[str] = mapped_column(String(500), unique=True)
    title: Mapped[str | None] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
