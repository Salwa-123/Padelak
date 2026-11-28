from fastapi import APIRouter, HTTPException, UploadFile, status

from app.core.config import settings
from app.deps import CurrentUser, DbSession
from app.schemas.user import UserRead, UserUpdate
from app.services import storage, users

router = APIRouter(prefix="/me", tags=["profile"])


@router.get("", response_model=UserRead)
def get_my_profile(user: CurrentUser, db: DbSession):
    return users.refresh_matches_played(db, user)


@router.patch("", response_model=UserRead)
def update_my_profile(data: UserUpdate, user: CurrentUser, db: DbSession):
    return users.update_profile(db, user, data)


@router.post("/photo", response_model=UserRead)
def upload_my_photo(file: UploadFile, user: CurrentUser, db: DbSession):
    if settings.is_demo:
        # Public demo: visitors can't show images to other visitors.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Photo uploads are turned off in the live demo")
    new_url = storage.save_upload(
        file,
        folder=f"users/{user.id}",
        allowed_types=storage.IMAGE_TYPES,
        max_bytes=settings.max_photo_mb * 1024 * 1024,
    )
    old_url, user.photo_url = user.photo_url, new_url
    db.commit()
    db.refresh(user)
    storage.delete_media(old_url)
    return user
