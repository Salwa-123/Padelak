from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Padel_app/ (the folder that contains app/)
BASE_DIR = Path(__file__).resolve().parents[2]

DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-in-env"


class Settings(BaseSettings):
    """All settings can be overridden with environment variables or a .env file
    (e.g. DATABASE_URL, JWT_SECRET)."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Padelak"
    # development: local work | demo: public live demo (fake payments, resets on restart) | production
    environment: str = "development"

    # SQLite for local development; docker-compose switches this to PostgreSQL.
    database_url: str = f"sqlite:///{(BASE_DIR / 'padelak.db').as_posix()}"

    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    bcrypt_rounds: int = 12  # password hashing cost; tests lower it for speed
    login_max_failures: int = 10  # failed logins per email before it is blocked...
    login_block_minutes: int = 15  # ...for this long
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    # Uploaded files (profile photos now; page photos/videos later).
    media_dir: Path = BASE_DIR / "media"
    media_url: str = "/media"
    max_photo_mb: int = 5  # profile photos
    max_page_image_mb: int = 10  # page photos
    max_video_mb: int = 50  # page videos

    cors_origins: list[str] = ["*"]

    # Courts & reservations
    default_timezone: str = "Africa/Cairo"
    reservation_durations: list[int] = [60, 90, 120]  # minutes
    reservation_hold_minutes: int = 15  # how long an unpaid booking keeps the slot
    booking_window_days: int = 14  # how far ahead players can book
    max_pending_reservations: int = 3  # unpaid holds per player at once

    # Payments
    payment_provider: str = "fake"  # "fake" for development; "paymob" later
    payment_webhook_secret: str = "dev-only-webhook-secret-change-me"
    currency: str = "EGP"
    card_setup_minutes: int = 30  # how long a "save a card" link stays valid
    payment_hold_extension_minutes: int = 5  # keep the slot while the card is being charged
    refund_cutoff_hours: int = 24  # paid bookings can be cancelled (and refunded) until this long before start

    # Tournaments
    tournament_deposit_per_player_piasters: int = 10000  # 100 EGP per player, paid when registering
    tournament_rating_points: list[float] = [0.3, 0.2, 0.1]  # added for 1st, 2nd, 3rd place
    max_player_rating: float = 7.0

    # Shop
    shop_delivery_fee_piasters: int = 5000  # flat 50 EGP per shop order
    max_cart_quantity: int = 10  # per product variant

    @property
    def is_demo(self) -> bool:
        return self.environment == "demo"

    def validate_for_environment(self) -> None:
        if self.environment == "production" and (
            self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32
        ):
            raise RuntimeError(
                "Set JWT_SECRET (at least 32 characters) before running Padelak in production."
            )
        if self.environment == "production" and self.payment_provider == "fake":
            raise RuntimeError("The fake payment provider can't be used in production.")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.validate_for_environment()
    return s


settings = get_settings()
