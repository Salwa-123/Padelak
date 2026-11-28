"""The current time, in one place so tests can freeze it."""

from datetime import datetime, timezone


def now() -> datetime:
    return datetime.now(timezone.utc)
