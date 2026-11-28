import enum
from datetime import datetime

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime
from app.models.user import User


class ReviewTarget(str, enum.Enum):
    coach = "coach"
    court = "court"


class Review(Base):
    """A player's star rating. One per player per target; sending again updates it."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("user_id", "target_type", "target_id", name="uq_reviews_user_target"),
        CheckConstraint("stars >= 1 AND stars <= 5", name="stars_range"),
        Index("ix_reviews_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_type: Mapped[ReviewTarget] = mapped_column(Enum(ReviewTarget, native_enum=False, length=20))
    target_id: Mapped[int] = mapped_column(Integer)
    stars: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(lazy="joined")
