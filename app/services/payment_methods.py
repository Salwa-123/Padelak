"""Saved cards ("Card **** 1234")."""

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.core.security import CARD_SETUP, create_purpose_token, decode_purpose_token
from app.models.payment import PaymentMethod
from app.models.user import User
from app.payments.base import CardSaved, InvalidWebhook, PaymentProvider


def list_for(db: Session, user: User) -> list[PaymentMethod]:
    return list(
        db.scalars(
            select(PaymentMethod)
            .where(PaymentMethod.user_id == user.id)
            .order_by(PaymentMethod.is_default.desc(), PaymentMethod.id.desc())
        )
    )


def start_setup(user: User, provider: PaymentProvider) -> tuple[str, datetime]:
    """Returns the provider page URL where the player enters the card, and when it expires."""
    ref, expires = create_purpose_token(CARD_SETUP, user.id, settings.card_setup_minutes)
    return provider.card_setup_url(ref), expires


def save_card(db: Session, provider_name: str, card: CardSaved) -> PaymentMethod:
    """Called from the provider's webhook once the card is tokenised."""
    user_id = decode_purpose_token(card.setup_ref, CARD_SETUP)
    if user_id is None:
        raise InvalidWebhook("Card setup reference is invalid or expired")

    existing = db.scalar(
        select(PaymentMethod).where(
            PaymentMethod.provider == provider_name, PaymentMethod.provider_token == card.token
        )
    )
    if existing:  # webhooks can arrive twice
        return existing

    has_cards = db.scalar(select(PaymentMethod.id).where(PaymentMethod.user_id == user_id).limit(1))
    pm = PaymentMethod(
        user_id=user_id,
        provider=provider_name,
        provider_token=card.token,
        brand=card.brand,
        last4=card.last4,
        exp_month=card.exp_month,
        exp_year=card.exp_year,
        is_default=has_cards is None,
    )
    db.add(pm)
    db.commit()
    db.refresh(pm)
    return pm


def get_own(db: Session, user: User, pm_id: int) -> PaymentMethod:
    pm = db.get(PaymentMethod, pm_id)
    if pm is None or pm.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Card not found")
    return pm


def set_default(db: Session, user: User, pm_id: int) -> PaymentMethod:
    pm = get_own(db, user, pm_id)
    for other in list_for(db, user):
        other.is_default = other.id == pm.id
    db.commit()
    db.refresh(pm)
    return pm


def delete(db: Session, user: User, pm_id: int) -> None:
    pm = get_own(db, user, pm_id)
    was_default = pm.is_default
    db.delete(pm)
    db.flush()
    if was_default:
        remaining = list_for(db, user)
        if remaining:
            remaining[0].is_default = True
    db.commit()


def for_payment(db: Session, user: User, pm_id: int | None) -> PaymentMethod:
    if pm_id is not None:
        pm = get_own(db, user, pm_id)
    else:
        pm = db.scalar(
            select(PaymentMethod).where(
                PaymentMethod.user_id == user.id, PaymentMethod.is_default
            )
        )
        if pm is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Add a card before paying"
            )
    now = clock.now()
    if (pm.exp_year, pm.exp_month) < (now.year, now.month):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "This card has expired. Please add a new one."
        )
    return pm
