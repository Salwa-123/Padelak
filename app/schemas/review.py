from datetime import datetime

from pydantic import BaseModel, Field


class ReviewIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)


class ReviewRead(BaseModel):
    id: int
    stars: int
    comment: str | None
    author_name: str
    created_at: datetime
