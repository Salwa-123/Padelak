"""A pretend payment provider for development and tests. Never moves real money.

Test cards (any future expiry, any 3-digit CVC):
    4242 4242 4242 4242   Visa, always succeeds
    5555 5555 5555 4444   Mastercard, always succeeds
    4000 0000 0000 0002   always declined
    4000 0000 0000 9995   declined: insufficient funds
Any other card number that passes the Luhn check succeeds.
"""

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import datetime
from uuid import uuid4

from app.payments.base import (
    CardSaved,
    ChargeResult,
    InvalidWebhook,
    PaymentProvider,
    PaymentUpdate,
    RefundResult,
    WebhookEvent,
)

SIGNATURE_HEADER = "x-fake-signature"

TEST_CARD_OUTCOMES = {
    "4000000000000002": "declined",
    "4000000000009995": "insufficient-funds",
}
FAILURE_REASONS = {
    "declined": "Card declined",
    "insufficient-funds": "Insufficient funds",
}


def luhn_ok(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def card_brand(number: str) -> str:
    if number.startswith("4"):
        return "visa"
    if number[:2] in {"51", "52", "53", "54", "55"} or 2221 <= int(number[:4]) <= 2720:
        return "mastercard"
    return "card"


class FakeProvider(PaymentProvider):
    name = "fake"

    def __init__(self, webhook_secret: str, base_url: str = ""):
        self._secret = webhook_secret.encode()
        self._base_url = base_url

    # ---- the provider's "hosted card page" (see app/routers/fake_provider.py) ----

    def card_setup_url(self, setup_ref: str) -> str:
        return f"{self._base_url}/fake-provider/card-setup?ref={setup_ref}"

    def tokenize(self, setup_ref: str, number: str, exp_month: int, exp_year: int, cvc: str, now: datetime) -> CardSaved:
        number = number.replace(" ", "").replace("-", "")
        if not number.isdigit() or not 13 <= len(number) <= 19 or not luhn_ok(number):
            raise ValueError("Invalid card number")
        if not 1 <= exp_month <= 12 or (exp_year, exp_month) < (now.year, now.month):
            raise ValueError("Card has expired")
        if not cvc.isdigit() or len(cvc) not in (3, 4):
            raise ValueError("Invalid CVC")
        outcome = TEST_CARD_OUTCOMES.get(number, "ok")
        return CardSaved(
            setup_ref=setup_ref,
            token=f"fake_tok_{outcome}_{uuid4().hex}",
            brand=card_brand(number),
            last4=number[-4:],
            exp_month=exp_month,
            exp_year=exp_year,
        )

    # ---- server-to-server API ----

    def charge(self, *, token: str, amount_piasters: int, currency: str, reference: str) -> ChargeResult:
        outcome = token.removeprefix("fake_tok_").rsplit("_", 1)[0]
        if outcome == "ok":
            return ChargeResult("succeeded", f"fake_pay_{uuid4().hex}")
        return ChargeResult("failed", f"fake_pay_{uuid4().hex}", FAILURE_REASONS.get(outcome, "Card declined"))

    def refund(self, *, provider_ref: str, amount_piasters: int) -> RefundResult:
        return RefundResult("succeeded", f"fake_refund_{uuid4().hex}")

    # ---- webhooks ----

    def sign(self, body: bytes) -> str:
        return hmac.new(self._secret, body, hashlib.sha256).hexdigest()

    def card_saved_webhook(self, card: CardSaved) -> tuple[dict[str, str], bytes]:
        """Builds the signed webhook the provider would send after a card is saved."""
        body = json.dumps({"type": "card.saved", "data": card.__dict__}).encode()
        return {SIGNATURE_HEADER: self.sign(body)}, body

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> WebhookEvent:
        signature = headers.get(SIGNATURE_HEADER, "")
        if not hmac.compare_digest(signature, self.sign(body)):
            raise InvalidWebhook("Bad signature")
        try:
            event = json.loads(body)
            data = event["data"]
            if event["type"] == "card.saved":
                return CardSaved(**data)
            if event["type"] == "payment.updated":
                return PaymentUpdate(**data)
        except (ValueError, KeyError, TypeError) as e:
            raise InvalidWebhook(f"Unreadable webhook: {e}") from e
        raise InvalidWebhook(f"Unknown event type {event.get('type')!r}")
