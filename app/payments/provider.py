from functools import lru_cache

from app.core.config import settings
from app.payments.base import PaymentProvider
from app.payments.fake import FakeProvider


@lru_cache
def get_provider() -> PaymentProvider:
    """FastAPI dependency: the configured payment provider."""
    if settings.payment_provider == "fake":
        return FakeProvider(settings.payment_webhook_secret)
    raise RuntimeError(f"Payment provider {settings.payment_provider!r} is not set up yet")
