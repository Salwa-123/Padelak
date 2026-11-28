from datetime import datetime, timedelta, timezone
from uuid import uuid4

import bcrypt
import jwt

from app.core.config import settings


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=settings.bcrypt_rounds)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


# Used when the email doesn't exist, so a failed login takes the same time
# either way (prevents guessing which emails are registered).
_DUMMY_HASH = hash_password("not-a-real-password")


def verify_password_or_dummy(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        verify_password(password, _DUMMY_HASH)
        return False
    return verify_password(password, password_hash)


# Every token says what it is for, so e.g. a card-setup link can never be used to log in.
ACCESS = "access"
CARD_SETUP = "card_setup"


def create_purpose_token(purpose: str, subject: int, minutes: int) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=minutes)
    payload = {"sub": str(subject), "purpose": purpose, "iat": now, "exp": expires, "jti": uuid4().hex}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), expires


def decode_purpose_token(token: str, purpose: str) -> int | None:
    """Returns the subject (user id), or None if invalid, expired or for another purpose."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("purpose") != purpose:
            return None
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def create_access_token(user_id: int) -> str:
    return create_purpose_token(ACCESS, user_id, settings.access_token_expire_minutes)[0]


def decode_access_token(token: str) -> int | None:
    return decode_purpose_token(token, ACCESS)
