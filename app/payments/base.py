"""What Padelak needs from a payment provider (fake now, Paymob later).

To add Paymob: write `PaymobProvider(PaymentProvider)` in app/payments/paymob.py,
then return it from `get_provider()` when PAYMENT_PROVIDER=paymob. Nothing else changes.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

Outcome = Literal["succeeded", "failed", "pending"]


class InvalidWebhook(Exception):
    """Bad signature or unreadable body: the request did not come from the provider."""


@dataclass
class ChargeResult:
    status: Outcome
    provider_ref: str | None
    failure_reason: str | None = None


@dataclass
class RefundResult:
    status: Outcome
    provider_ref: str | None
    failure_reason: str | None = None


# ---- webhook events, normalised from each provider's own format ----


@dataclass
class CardSaved:
    setup_ref: str  # the reference we gave the provider when the card setup started
    token: str
    brand: str
    last4: str
    exp_month: int
    exp_year: int


@dataclass
class PaymentUpdate:
    reference: str  # our reference, e.g. "padelak-payment-12"
    status: Outcome
    provider_ref: str | None
    failure_reason: str | None = None


WebhookEvent = CardSaved | PaymentUpdate


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    def card_setup_url(self, setup_ref: str) -> str:
        """URL of the provider's page where the player types their card details."""

    @abstractmethod
    def charge(self, *, token: str, amount_piasters: int, currency: str, reference: str) -> ChargeResult:
        """Charges a saved card. `reference` is unique per payment attempt."""

    @abstractmethod
    def refund(self, *, provider_ref: str, amount_piasters: int) -> RefundResult:
        ...

    @abstractmethod
    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> WebhookEvent:
        """Verifies the signature and returns the event. Raises InvalidWebhook."""
