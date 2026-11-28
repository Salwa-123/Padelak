import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    Integer,
    Numeric,
    String,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Role(str, enum.Enum):
    player = "player"
    court_owner = "court_owner"
    coach = "coach"
    admin = "admin"


class Gender(str, enum.Enum):
    female = "female"
    male = "male"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("rating >= 1 AND rating <= 7", name="rating_range"),
        CheckConstraint("matches_played >= 0", name="matches_played_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(
        Enum(Role, native_enum=False, length=20), default=Role.player
    )
    gender: Mapped[Gender | None] = mapped_column(Enum(Gender, native_enum=False, length=10))
    photo_url: Mapped[str | None] = mapped_column(String(500))

    # Padel level 1.0 - 7.0. Only the system changes it (e.g. tournament wins).
    rating: Mapped[float] = mapped_column(
        Numeric(3, 1, asdecimal=False), default=1.0, server_default="1.0"
    )
    matches_played: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    city: Mapped[str | None] = mapped_column(String(100))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    # Opt-in: only players who switch this on appear in "Find partners".
    open_to_play: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
