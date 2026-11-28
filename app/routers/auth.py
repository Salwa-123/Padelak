from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.core.config import settings
from app.core.ratelimit import FailedAttemptLimiter
from app.core.security import create_access_token
from app.deps import DbSession
from app.schemas.user import Token, UserCreate, UserRead
from app.services import users

router = APIRouter(prefix="/auth", tags=["auth"])

login_limiter = FailedAttemptLimiter(settings.login_max_failures, settings.login_block_minutes * 60)
DEMO_EMAIL_DOMAIN = "@padelak.dev"  # accounts created by `python -m app.cli seed-demo`


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(data: UserCreate, db: DbSession):
    return users.register(db, data)


@router.post("/login", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    """Form fields: `username` = the user's email, `password`.
    After 10 wrong passwords for one email, logging in is blocked for 15 minutes."""
    key = form.username.strip().lower()
    # In the public demo, the shared demo accounts (whose password is public anyway) can't be
    # locked, otherwise one visitor could block them for everyone.
    limited = not (settings.is_demo and key.endswith(DEMO_EMAIL_DOMAIN))
    if limited and login_limiter.blocked(key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many failed attempts. Try again in {settings.login_block_minutes} minutes.",
        )
    user = users.authenticate(db, form.username, form.password)
    if user is None:
        if limited:
            login_limiter.fail(key)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    login_limiter.reset(key)
    return Token(access_token=create_access_token(user.id))
