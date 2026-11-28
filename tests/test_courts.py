from datetime import timedelta

import pytest

from tests.conftest import bearer, register
from tests.helpers import DOWNTOWN, NEW_CAIRO, NOW, book, make_club, make_court

# ---------- owners ----------


def test_owner_creates_club_and_courts(client, owner):
    club = make_club(client, owner)
    make_court(client, owner, club["id"], "Court A")
    make_court(client, owner, club["id"], "Court B")
    mine = client.get("/my/clubs", headers=owner).json()
    assert [c["name"] for c in mine[0]["courts"]] == ["Court A", "Court B"]
    assert mine[0]["timezone"] == "Africa/Cairo"


def test_duplicate_court_name_rejected(client, owner):
    club = make_club(client, owner)
    make_court(client, owner, club["id"], "Court A")
    r = client.post(
        f"/my/clubs/{club['id']}/courts",
        headers=owner,
        json={"name": "Court A", "price_per_hour_piasters": 1000},
    )
    assert r.status_code == 409


def test_players_cannot_create_clubs(client, players):
    p1, _ = players
    r = client.post("/my/clubs", headers=p1, json={})
    assert r.status_code == 403


def test_owner_cannot_touch_other_owners_club(client, owner):
    club = make_club(client, owner)
    court = make_court(client, owner, club["id"])
    register(client, email="other@example.com", role="court_owner")
    other = bearer(client, email="other@example.com")
    assert client.patch(f"/my/clubs/{club['id']}", headers=other, json={"name": "Mine"}).status_code == 404
    assert client.patch(f"/my/courts/{court['id']}", headers=other, json={"price_per_hour_piasters": 1}).status_code == 404
    assert client.get("/my/clubs", headers=other).json() == []


def test_opening_hours_must_be_half_hours(client, owner):
    r = client.post(
        "/my/clubs",
        headers=owner,
        json={"name": "X Club", "city": "Cairo", "latitude": 30, "longitude": 31, "opens_at": "08:15", "closes_at": "22:00"},
    )
    assert r.status_code == 422


def test_owner_updates_price_and_hides_court(client, owner, players):
    club = make_club(client, owner)
    court = make_court(client, owner, club["id"])
    r = client.patch(f"/my/courts/{court['id']}", headers=owner, json={"price_per_hour_piasters": 70000})
    assert r.json()["price_per_hour_piasters"] == 70000
    client.patch(f"/my/courts/{court['id']}", headers=owner, json={"is_active": False})
    assert client.get(f"/courts/{court['id']}").status_code == 404
    assert client.get("/courts").json() == []


# ---------- search ----------


def test_courts_near_me_sorted_by_distance(client, owner, frozen):
    far = make_club(client, owner, "New Cairo Padel", NEW_CAIRO)
    near = make_club(client, owner, "Downtown Padel", DOWNTOWN)
    make_court(client, owner, far["id"], "Court 1")
    make_court(client, owner, near["id"], "Court A")

    # standing ~1 km from downtown
    r = client.get("/courts", params={"lat": 30.05, "lng": 31.24, "radius_km": 50}).json()
    assert [c["club"]["name"] for c in r] == ["Downtown Padel", "New Cairo Padel"]
    assert r[0]["distance_km"] < 2 < 20 < r[1]["distance_km"] < 25

    r = client.get("/courts", params={"lat": 30.05, "lng": 31.24, "radius_km": 5}).json()
    assert [c["club"]["name"] for c in r] == ["Downtown Padel"]

    assert client.get("/courts", params={"lat": 30.05}).status_code == 422
    assert len(client.get("/courts", params={"city": "cairo"}).json()) == 2
    assert client.get("/courts", params={"city": "Alexandria"}).json() == []


def test_matches_today_counts_active_bookings(client, court, players):
    p1, p2 = players
    assert book(client, p1, court["id"], "2026-12-01T19:00:00+02:00").status_code == 201
    assert book(client, p2, court["id"], "2026-12-01T21:00:00+02:00").status_code == 201
    assert book(client, p2, court["id"], "2026-12-02T21:00:00+02:00").status_code == 201  # tomorrow
    r = client.get("/courts").json()
    assert r[0]["matches_today"] == 2


# ---------- availability ----------


def test_availability_week_view(client, court, players):
    r = client.get(f"/courts/{court['id']}/availability", params={"duration_minutes": 90})
    assert r.status_code == 200
    body = r.json()
    assert body["price_piasters"] == 90000  # 600 EGP/h * 1.5h
    assert len(body["days"]) == 7
    today, tomorrow = body["days"][0], body["days"][1]
    assert today["date"] == "2026-12-01" and today["weekday"] == "Tuesday"

    # now is 08:00, so today starts 08:30; club closes 02:00 so last 90-min start is 00:30
    assert today["slots"][0]["starts_at"] == "2026-12-01T08:30:00+02:00"
    assert today["slots"][-1]["starts_at"] == "2026-12-02T00:30:00+02:00"
    assert len(today["slots"]) == 33
    assert tomorrow["slots"][0]["starts_at"] == "2026-12-02T08:00:00+02:00"
    assert len(tomorrow["slots"]) == 34

    # booking 19:00-20:30 removes every start that would overlap it (18:00 .. 20:00)
    p1, _ = players
    book(client, p1, court["id"], "2026-12-01T19:00:00+02:00")
    today = client.get(f"/courts/{court['id']}/availability").json()["days"][0]
    starts = [s["starts_at"][11:16] for s in today["slots"]]
    assert len(today["slots"]) == 28
    assert "17:30" in starts and "20:30" in starts
    assert not {"18:00", "18:30", "19:00", "19:30", "20:00"} & set(starts)


def test_availability_bad_duration(client, court):
    assert client.get(f"/courts/{court['id']}/availability", params={"duration_minutes": 45}).status_code == 422


# ---------- booking ----------


def test_book_court(client, court, players):
    p1, _ = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "pending_payment"
    assert body["price_piasters"] == 90000
    assert body["court_name"] == "Court A" and body["club_name"] == "Downtown Padel"
    assert body["ends_at"] == "2026-12-05T20:30:00+02:00"
    assert body["expires_at"] == "2026-12-01T08:15:00+02:00"  # 15 min hold


def test_time_without_offset_means_club_time(client, court, players):
    p1, _ = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00")
    assert r.json()["starts_at"] == "2026-12-05T19:00:00+02:00"


def test_no_double_booking(client, court, players):
    p1, p2 = players
    assert book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").status_code == 201
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 409
    assert book(client, p2, court["id"], "2026-12-05T20:00:00+02:00").status_code == 409  # overlaps
    assert book(client, p2, court["id"], "2026-12-05T20:30:00+02:00").status_code == 201  # right after


@pytest.mark.parametrize(
    "starts_at, duration",
    [
        ("2026-12-05T19:15:00+02:00", 90),  # not on half hour
        ("2026-12-05T03:00:00+02:00", 90),  # club closed (02:00-08:00)
        ("2026-12-02T01:00:00+02:00", 90),  # runs past closing at 02:00
        ("2026-12-05T07:30:00+02:00", 60),  # before opening
        ("2026-12-01T07:00:00+02:00", 60),  # in the past
        ("2026-12-20T19:00:00+02:00", 90),  # more than 14 days ahead
        ("2026-12-05T19:00:00+02:00", 45),  # bad duration
    ],
)
def test_invalid_bookings(client, court, players, starts_at, duration):
    p1, _ = players
    assert book(client, p1, court["id"], starts_at, duration).status_code == 422


def test_after_midnight_booking_allowed(client, court, players):
    p1, _ = players
    assert book(client, p1, court["id"], "2026-12-02T00:30:00+02:00").status_code == 201


def test_cancel_frees_the_slot(client, court, players):
    p1, p2 = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()
    assert client.post(f"/reservations/{r['id']}/cancel", headers=p2).status_code == 404  # not yours
    c = client.post(f"/reservations/{r['id']}/cancel", headers=p1)
    assert c.json()["status"] == "cancelled"
    assert client.post(f"/reservations/{r['id']}/cancel", headers=p1).status_code == 409
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 201


def test_unpaid_hold_expires_and_frees_the_slot(client, court, players, frozen):
    p1, p2 = players
    book(client, p1, court["id"], "2026-12-05T19:00:00+02:00")
    frozen["now"] = NOW + timedelta(minutes=16)
    assert book(client, p2, court["id"], "2026-12-05T19:00:00+02:00").status_code == 201
    assert client.get("/me/reservations", headers=p1).json() == []
    past = client.get("/me/reservations", headers=p1, params={"when": "past"}).json()
    assert past[0]["status"] == "expired"


def test_limit_on_unpaid_holds(client, court, players):
    p1, _ = players
    for hour in (10, 12, 14):
        assert book(client, p1, court["id"], f"2026-12-05T{hour}:00:00+02:00").status_code == 201
    assert book(client, p1, court["id"], "2026-12-05T16:00:00+02:00").status_code == 409


def test_my_reservations_upcoming(client, court, players):
    p1, _ = players
    book(client, p1, court["id"], "2026-12-06T19:00:00+02:00")
    book(client, p1, court["id"], "2026-12-05T19:00:00+02:00")
    mine = client.get("/me/reservations", headers=p1).json()
    assert [m["starts_at"][:10] for m in mine] == ["2026-12-05", "2026-12-06"]


def test_owner_sees_bookings_for_business_day(client, owner, court, players):
    p1, _ = players
    book(client, p1, court["id"], "2026-12-05T19:00:00+02:00")
    book(client, p1, court["id"], "2026-12-06T00:30:00+02:00")  # after midnight = still the 5th's business day
    club_id = court["club_id"]
    r = client.get(f"/my/clubs/{club_id}/reservations", headers=owner, params={"date": "2026-12-05"})
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 2
    assert rows[0]["player_name"] == "Sara"
