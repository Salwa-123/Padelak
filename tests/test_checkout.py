import json
from datetime import timedelta

import pytest

from app.payments.fake import SIGNATURE_HEADER
from app.payments.provider import get_provider
from tests.helpers import DECLINED, MASTERCARD, NO_FUNDS, NOW, VISA, add_card, book, pay


def checkout(client, headers, reservation_id):
    return client.post(
        "/checkout",
        headers=headers,
        json={"items": [{"kind": "court_reservation", "id": reservation_id}]},
    )


def booked_and_paid(client, headers, court_id, starts_at="2026-12-05T19:00:00+02:00"):
    r = book(client, headers, court_id, starts_at).json()
    order = checkout(client, headers, r["id"]).json()
    assert pay(client, headers, order["id"]).status_code == 200
    return r, order


# ---------- saved cards ----------


def test_save_cards_and_default(client, players, frozen):
    p1, _ = players
    assert add_card(client, p1).json() == {"status": "saved", "brand": "visa", "last4": "4242"}
    add_card(client, p1, MASTERCARD)
    cards = client.get("/me/payment-methods", headers=p1).json()
    assert [(c["brand"], c["last4"], c["is_default"]) for c in cards] == [
        ("visa", "4242", True),
        ("mastercard", "4444", False),
    ]
    mc = cards[1]["id"]
    client.post(f"/me/payment-methods/{mc}/default", headers=p1)
    assert client.get("/me/payment-methods", headers=p1).json()[0]["last4"] == "4444"

    # deleting the default card makes another one default
    assert client.delete(f"/me/payment-methods/{mc}", headers=p1).status_code == 204
    remaining = client.get("/me/payment-methods", headers=p1).json()
    assert len(remaining) == 1 and remaining[0]["is_default"] is True


def test_no_card_numbers_or_tokens_exposed(client, players, frozen):
    p1, _ = players
    add_card(client, p1)
    card = client.get("/me/payment-methods", headers=p1).json()[0]
    assert set(card) == {"id", "brand", "last4", "exp_month", "exp_year", "is_default"}


@pytest.mark.parametrize(
    "number, exp_year", [("4242424242424241", 2030), (VISA, 2025), ("abcd", 2030)]
)
def test_invalid_cards_rejected(client, players, frozen, number, exp_year):
    p1, _ = players
    assert add_card(client, p1, number, exp_year).status_code == 422


def test_bad_or_forged_setup_ref(client, players, frozen):
    p1, _ = players
    r = client.post(
        "/fake-provider/card-setup",
        json={"ref": "forged", "card_number": VISA, "exp_month": 12, "exp_year": 2030, "cvc": "123"},
    )
    assert r.status_code == 400
    # a login token is not a card-setup reference, and vice versa
    login_token = p1["Authorization"].split()[1]
    r = client.post(
        "/fake-provider/card-setup",
        json={"ref": login_token, "card_number": VISA, "exp_month": 12, "exp_year": 2030, "cvc": "123"},
    )
    assert r.status_code == 400
    setup_ref = client.post("/me/payment-methods/setup", headers=p1).json()["redirect_url"].split("ref=")[1]
    assert client.get("/me", headers={"Authorization": f"Bearer {setup_ref}"}).status_code == 401


def test_fake_card_page_escapes_ref(client):
    evil = "</script><script>alert(1)</script>"
    page = client.get("/fake-provider/card-setup", params={"ref": evil})
    assert page.status_code == 200
    assert "<script>alert(1)" not in page.text


def test_webhook_signature_required(client, players, frozen):
    body = json.dumps({"type": "card.saved", "data": {}}).encode()
    r = client.post("/webhooks/payments/fake", content=body, headers={SIGNATURE_HEADER: "nope"})
    assert r.status_code == 400
    assert client.post("/webhooks/payments/paymob", content=body).status_code == 404


def test_cannot_touch_other_players_cards(client, players, frozen):
    p1, p2 = players
    add_card(client, p1)
    pm = client.get("/me/payment-methods", headers=p1).json()[0]["id"]
    assert client.delete(f"/me/payment-methods/{pm}", headers=p2).status_code == 404


# ---------- checkout & pay ----------


def test_checkout_and_pay_confirms_booking(client, court, players):
    p1, _ = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()

    order = checkout(client, p1, r["id"])
    assert order.status_code == 201
    order = order.json()
    assert order["status"] == "pending"
    assert order["total_piasters"] == 90000 and order["currency"] == "EGP"
    assert order["items"][0]["description"] == "Court A, Downtown Padel, Sat 05 Dec 19:00 (90 min)"

    paid = pay(client, p1, order["id"])
    assert paid.status_code == 200
    assert paid.json()["status"] == "paid"

    mine = client.get("/me/reservations", headers=p1).json()
    assert mine[0]["status"] == "confirmed" and mine[0]["expires_at"] is None

    assert pay(client, p1, order["id"]).status_code == 409  # can't pay twice
    assert checkout(client, p1, r["id"]).status_code == 409  # already paid


def test_paid_booking_keeps_slot_after_hold_time(client, court, players, frozen):
    p1, p2 = players
    add_card(client, p1)
    booked_and_paid(client, p1, court["id"])
    frozen["now"] = NOW + timedelta(hours=2)
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 409
    assert client.get("/me/reservations", headers=p1).json()[0]["status"] == "confirmed"


@pytest.mark.parametrize("card, reason", [(DECLINED, "Card declined"), (NO_FUNDS, "Insufficient funds")])
def test_declined_card_then_retry_with_another(client, court, players, card, reason):
    p1, _ = players
    add_card(client, p1, card)
    add_card(client, p1, MASTERCARD)
    cards = client.get("/me/payment-methods", headers=p1).json()
    bad = next(c["id"] for c in cards if c["is_default"])
    good = next(c["id"] for c in cards if not c["is_default"])

    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    order = checkout(client, p1, r["id"]).json()
    declined = pay(client, p1, order["id"], bad)
    assert declined.status_code == 402
    assert reason in declined.json()["detail"]
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["status"] == "pending"
    assert client.get("/me/reservations", headers=p1).json()[0]["status"] == "pending_payment"

    assert pay(client, p1, order["id"], good).json()["status"] == "paid"


def test_pay_without_card(client, court, players):
    p1, _ = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    order = checkout(client, p1, r["id"]).json()
    assert pay(client, p1, order["id"]).status_code == 422


def test_hold_expired_before_paying(client, court, players, frozen):
    p1, _ = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    order = checkout(client, p1, r["id"]).json()
    frozen["now"] = NOW + timedelta(minutes=16)
    assert pay(client, p1, order["id"]).status_code == 409
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["status"] == "cancelled"
    assert checkout(client, p1, r["id"]).status_code == 409


def test_paying_just_before_hold_ends_works(client, court, players, frozen):
    p1, _ = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    order = checkout(client, p1, r["id"]).json()
    frozen["now"] = NOW + timedelta(minutes=14, seconds=59)
    assert pay(client, p1, order["id"]).json()["status"] == "paid"


def test_new_checkout_replaces_old_unpaid_one(client, court, players):
    p1, _ = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    first = checkout(client, p1, r["id"]).json()
    second = checkout(client, p1, r["id"]).json()
    assert client.get(f"/orders/{first['id']}", headers=p1).json()["status"] == "cancelled"
    assert pay(client, p1, first["id"]).status_code == 409
    assert pay(client, p1, second["id"]).json()["status"] == "paid"


def test_cannot_checkout_or_pay_for_others(client, court, players):
    p1, p2 = players
    add_card(client, p2)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    assert checkout(client, p2, r["id"]).status_code == 404
    order = checkout(client, p1, r["id"]).json()
    assert pay(client, p2, order["id"]).status_code == 404
    assert client.get(f"/orders/{order['id']}", headers=p2).status_code == 404


def test_duplicate_items_rejected(client, court, players):
    p1, _ = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    item = {"kind": "court_reservation", "id": r["id"]}
    assert client.post("/checkout", headers=p1, json={"items": [item, item]}).status_code == 422


# ---------- cancellations & refunds ----------


def test_cancel_paid_booking_refunds(client, court, players):
    p1, p2 = players
    add_card(client, p1)
    r, order = booked_and_paid(client, p1, court["id"])
    c = client.post(f"/reservations/{r['id']}/cancel", headers=p1)
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    o = client.get(f"/orders/{order['id']}", headers=p1).json()
    assert o["status"] == "refunded"
    assert o["items"][0]["status"] == "refunded"
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 201


def test_no_cancel_of_paid_booking_within_24h(client, court, players, frozen):
    p1, _ = players
    add_card(client, p1)
    # starts exactly 24 hours after "now"
    r, order = booked_and_paid(client, p1, court["id"], "2026-12-02T08:00:00+02:00")
    frozen["now"] = NOW + timedelta(hours=1)  # now only 23 hours before the start
    assert client.post(f"/reservations/{r['id']}/cancel", headers=p1).status_code == 409
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["status"] == "paid"


def test_late_payment_for_released_slot_is_refunded(client, court, players, frozen, session_factory):
    """If the provider reports success after the slot was given to someone else,
    the player gets their money back automatically."""
    from app.models import Payment, PaymentStatus
    from app.services import checkout as checkout_service

    p1, p2 = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    order = checkout(client, p1, r["id"]).json()
    with session_factory() as db:  # a charge that is still "pending" at the provider
        db.add(Payment(order_id=order["id"], provider="fake", amount_piasters=90000, currency="EGP", status=PaymentStatus.pending))
        db.commit()
        payment_id = db.query(Payment).one().id

    frozen["now"] = NOW + timedelta(minutes=20)
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 201

    provider = get_provider()
    body = json.dumps({"type": "payment.updated", "data": {
        "reference": checkout_service.payment_reference(payment_id),
        "status": "succeeded", "provider_ref": "fake_pay_late"}}).encode()
    hook = client.post("/webhooks/payments/fake", content=body, headers={SIGNATURE_HEADER: provider.sign(body)})
    assert hook.status_code == 200
    # sending the same webhook again changes nothing
    client.post("/webhooks/payments/fake", content=body, headers={SIGNATURE_HEADER: provider.sign(body)})

    with session_factory() as db:
        payment = db.get(Payment, payment_id)
        assert payment.status == PaymentStatus.succeeded
        assert len(payment.refunds) == 1 and payment.refunds[0].amount_piasters == 90000
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["status"] == "cancelled"
