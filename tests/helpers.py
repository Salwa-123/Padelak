"""Shared test data and API helpers."""

from datetime import datetime, timezone

# Tuesday 1 Dec 2026, 08:00 in Cairo (UTC+2). Tests run with the clock frozen here.
NOW = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)

DOWNTOWN = {"lat": 30.0444, "lng": 31.2357}  # Tahrir
NEW_CAIRO = {"lat": 30.0300, "lng": 31.4700}  # ~22 km east


def make_club(client, headers, name="Downtown Padel", where=DOWNTOWN, opens="08:00", closes="02:00"):
    r = client.post(
        "/my/clubs",
        headers=headers,
        json={
            "name": name,
            "city": "Cairo",
            "latitude": where["lat"],
            "longitude": where["lng"],
            "opens_at": opens,
            "closes_at": closes,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def make_court(client, headers, club_id, name="Court A", price=60000):
    r = client.post(
        f"/my/clubs/{club_id}/courts",
        headers=headers,
        json={"name": name, "price_per_hour_piasters": price},
    )
    assert r.status_code == 201, r.text
    return r.json()


VISA = "4242 4242 4242 4242"
MASTERCARD = "5555555555554444"
DECLINED = "4000000000000002"
NO_FUNDS = "4000000000009995"


def add_card(client, headers, number=VISA, exp_year=2030):
    """Saves a card through the fake provider's card page, like the app would."""
    setup = client.post("/me/payment-methods/setup", headers=headers)
    assert setup.status_code == 200
    ref = setup.json()["redirect_url"].split("ref=", 1)[1]
    return client.post(
        "/fake-provider/card-setup",
        json={"ref": ref, "card_number": number, "exp_month": 12, "exp_year": exp_year, "cvc": "123"},
    )


def pay(client, headers, order_id, pm_id=None):
    body = {"payment_method_id": pm_id} if pm_id else {}
    return client.post(f"/orders/{order_id}/pay", headers=headers, json=body)


def book(client, headers, court_id, starts_at, duration=90):
    return client.post(
        "/reservations",
        headers=headers,
        json={"court_id": court_id, "starts_at": starts_at, "duration_minutes": duration},
    )
