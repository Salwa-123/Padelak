from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.user import Gender, Role


class UserCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    gender: Gender | None = None
    # Court owners and coaches sign up themselves; admins are never created via the API.
    role: Role = Role.player

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Name must be at least 2 characters")
        return v

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password is too long")
        return v

    @field_validator("role")
    @classmethod
    def no_admin_signup(cls, v: Role) -> Role:
        if v == Role.admin:
            raise ValueError("Cannot sign up as admin")
        return v


class UserUpdate(BaseModel):
    """Fields a user may change on their own profile. Rating and
    matches_played are not here on purpose: only the system updates them."""

    name: str | None = Field(default=None, min_length=2, max_length=100)
    gender: Gender | None = None
    city: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    open_to_play: bool | None = Field(
        default=None, description="Show me in Find partners (name, rating, distance only)"
    )


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    name: str
    role: Role
    gender: Gender | None
    photo_url: str | None
    rating: float
    matches_played: int
    city: str | None
    latitude: float | None
    longitude: float | None
    open_to_play: bool
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
