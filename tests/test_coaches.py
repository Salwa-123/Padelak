from datetime import timedelta

import pytest

from tests.conftest import bearer, register
from tests.helpers import NOW, add_card, book, make_club, make_court, pay

# NOW = Tuesday 1 Dec 2026, 08:00 Cairo. weekday 1 = Tuesday.
TUESDAY_4PM = "2026-12-01T16:00:00+02:00"


def checkout(client, headers, *items):
    return client.post(
        "/checkout", headers=headers, json={"items": [{"kind": k, "id": i} for k, i in items]}
    )


@pytest.fixture
def coach_user(client):
    register(client, email="coach@example.com", role="coach")
    return bearer(client, email="coach@example.com")


@pytest.fixture
def coach(client, coach_user, court):
    """A coach at the court's club: Tuesdays 16:00-20:00, 500 EGP/hour."""
    club_id = court["club_id"]
    r = client.put(
        "/my/coach-profile",
        headers=coach_user,
        json={"bio": "Former pro", "years_experience": 8, "price_per_hour_piasters": 50000, "club_ids": [club_id]},
    )
    assert r.status_code == 200, r.text
    r = client.put(
        "/my/coach-profile/availability",
        headers=coach_user,
        json={"windows": [{"club_id": club_id, "weekday": 1, "starts_at": "16:00", "ends_at": "20:00"}]},
    )
    assert r.status_code == 200, r.text
    return r.json()


def book_coach(client, headers, coach_id, starts_at=TUESDAY_4PM, duration=60):
    return client.post(
        "/coach-sessions",
        headers=headers,
        json={"coach_id": coach_id, "starts_at": starts_at, "duration_minutes": duration},
    )


def paid_session(client, headers, coach_id, starts_at=TUESDAY_4PM):
    add_card(client, headers)
    s = book_coach(client, headers, coach_id, starts_at).json()
    order = checkout(client, headers, ("coach_session", s["id"])).json()
    assert pay(client, headers, order["id"]).json()["status"] == "paid"
    return s, order


# ---------- coach profile ----------


def test_coach_creates_profile(client, coach):
    assert coach["name"] == "Sara"
    assert [c["name"] for c in coach["clubs"]] == ["Downtown Padel"]
    assert coach["availability"][0]["weekday_name"] == "Tuesday"
    assert coach["rating_avg"] is None and coach["rating_count"] == 0


def test_only_coaches_have_coach_profiles(client, players, court):
    p1, _ = players
    r = client.put("/my/coach-profile", headers=p1, json={"price_per_hour_piasters": 1, "club_ids": [court["club_id"]]})
    assert r.status_code == 403


def test_profile_validation(client, coach_user, court):
    assert client.get("/my/coach-profile", headers=coach_user).status_code == 404
    bad_club = client.put("/my/coach-profile", headers=coach_user, json={"price_per_hour_piasters": 50000, "club_ids": [999]})
    assert bad_club.status_code == 422


def test_availability_validation(client, coach_user, coach, owner):
    club_id = coach["clubs"][0]["id"]
    url = "/my/coach-profile/availability"
    overlap = [
        {"club_id": club_id, "weekday": 2, "starts_at": "16:00", "ends_at": "18:00"},
        {"club_id": club_id, "weekday": 2, "starts_at": "17:30", "ends_at": "19:00"},
    ]
    assert client.put(url, headers=coach_user, json={"windows": overlap}).status_code == 422
    backwards = [{"club_id": club_id, "weekday": 2, "starts_at": "18:00", "ends_at": "16:00"}]
    assert client.put(url, headers=coach_user, json={"windows": backwards}).status_code == 422
    other_club = make_club(client, owner, "Other Club")
    elsewhere = [{"club_id": other_club["id"], "weekday": 2, "starts_at": "16:00", "ends_at": "18:00"}]
    assert client.put(url, headers=coach_user, json={"windows": elsewhere}).status_code == 422


# ---------- browsing ----------


def test_find_coaches(client, coach, owner):
    cards = client.get("/coaches").json()
    assert len(cards) == 1
    assert cards[0]["clubs"][0]["name"] == "Downtown Padel" and cards[0]["price_per_hour_piasters"] == 50000
    assert len(client.get("/coaches", params={"club_id": coach["clubs"][0]["id"]}).json()) == 1
    other = make_club(client, owner, "Other Club")
    assert client.get("/coaches", params={"club_id": other["id"]}).json() == []
    page = client.get(f"/coaches/{coach['id']}").json()
    assert page["bio"] == "Former pro" and page["recent_reviews"] == []


def test_inactive_coach_hidden(client, coach_user, coach):
    body = {"price_per_hour_piasters": 50000, "club_ids": [coach["clubs"][0]["id"]], "is_active": False}
    client.put("/my/coach-profile", headers=coach_user, json=body)
    assert client.get("/coaches").json() == []
    assert client.get(f"/coaches/{coach['id']}").status_code == 404


def test_coach_availability(client, coach):
    body = client.get(f"/coaches/{coach['id']}/availability", params={"duration_minutes": 60}).json()
    assert body["price_piasters"] == 50000
    tuesday, wednesday = body["days"][0], body["days"][1]
    starts = [s["starts_at"][11:16] for s in tuesday["slots"]]
    assert starts == ["16:00", "16:30", "17:00", "17:30", "18:00", "18:30", "19:00"]
    assert tuesday["slots"][0]["club"]["name"] == "Downtown Padel"
    assert wednesday["slots"] == []
    assert len(body["days"][-1]["slots"]) == 0 and len(body["days"]) == 7


# ---------- booking ----------


def test_book_a_coach(client, coach, players):
    p1, p2 = players
    r = book_coach(client, p1, coach["id"], duration=90)
    assert r.status_code == 201
    s = r.json()
    assert s["status"] == "pending_payment" and s["price_piasters"] == 75000
    assert s["coach_name"] == "Sara" and s["club"]["name"] == "Downtown Padel"

    assert book_coach(client, p2, coach["id"], "2026-12-01T17:00:00+02:00").status_code == 409  # overlaps
    starts = [x["starts_at"][11:16] for x in client.get(f"/coaches/{coach['id']}/availability").json()["days"][0]["slots"]]
    assert starts == ["17:30", "18:00", "18:30", "19:00"]


@pytest.mark.parametrize(
    "starts_at, duration",
    [
        ("2026-12-01T19:30:00+02:00", 60),  # runs past 20:00
        ("2026-12-02T16:00:00+02:00", 60),  # Wednesday: not available
        ("2026-12-01T16:15:00+02:00", 60),  # not on the half hour
        ("2026-12-01T16:00:00+02:00", 45),  # bad duration
    ],
)
def test_invalid_coach_bookings(client, coach, players, starts_at, duration):
    p1, _ = players
    assert book_coach(client, p1, coach["id"], starts_at, duration).status_code == 422


def test_coach_cannot_book_self(client, coach_user, coach):
    assert book_coach(client, coach_user, coach["id"]).status_code == 422


def test_unpaid_coach_hold_expires(client, coach, players, frozen):
    p1, p2 = players
    book_coach(client, p1, coach["id"])
    frozen["now"] = NOW + timedelta(minutes=16)
    assert book_coach(client, p2, coach["id"]).status_code == 201
    assert client.get("/me/coach-sessions", headers=p1, params={"when": "past"}).json()[0]["status"] == "expired"


# ---------- paying ----------


def test_pay_for_coach_session(client, coach, players, coach_user):
    p1, _ = players
    s, order = paid_session(client, p1, coach["id"])
    assert order["items"][0]["description"] == "Coaching with Sara, Downtown Padel, Tue 01 Dec 16:00 (60 min)"
    assert client.get("/me/coach-sessions", headers=p1).json()[0]["status"] == "confirmed"
    player_id = client.get("/me", headers=p1).json()["id"]
    mine = client.get("/my/coach-profile/sessions", headers=coach_user).json()
    assert [(m["id"], m["player_id"], m["status"]) for m in mine] == [(s["id"], player_id, "confirmed")]


def test_court_and_coach_in_one_checkout(client, coach, court, players):
    p1, _ = players
    add_card(client, p1)
    r = book(client, p1, court["id"], "2026-12-01T16:00:00+02:00", 60).json()
    s = book_coach(client, p1, coach["id"]).json()
    order = checkout(client, p1, ("court_reservation", r["id"]), ("coach_session", s["id"])).json()
    assert order["total_piasters"] == 60000 + 50000
    assert pay(client, p1, order["id"]).json()["status"] == "paid"
    assert client.get("/me/reservations", headers=p1).json()[0]["status"] == "confirmed"
    assert client.get("/me/coach-sessions", headers=p1).json()[0]["status"] == "confirmed"


def test_cancel_paid_session_refunds(client, coach, players):
    p1, p2 = players
    s, order = paid_session(client, p1, coach["id"], "2026-12-08T16:00:00+02:00")
    c = client.post(f"/coach-sessions/{s['id']}/cancel", headers=p1)
    assert c.json()["status"] == "cancelled"
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["status"] == "refunded"
    assert book_coach(client, p2, coach["id"], "2026-12-08T16:00:00+02:00").status_code == 201


def test_no_cancel_of_paid_session_within_24h(client, coach, players):
    p1, _ = players
    s, _ = paid_session(client, p1, coach["id"])  # today 16:00, 8 hours away
    assert client.post(f"/coach-sessions/{s['id']}/cancel", headers=p1).status_code == 409


# ---------- reviews ----------


def test_rate_coach_after_session(client, coach, players, frozen):
    p1, p2 = players
    url = f"/coaches/{coach['id']}/reviews"
    assert client.post(url, headers=p1, json={"stars": 5}).status_code == 403  # no session yet

    paid_session(client, p1, coach["id"], "2026-12-01T16:00:00+02:00")
    paid_session(client, p2, coach["id"], "2026-12-01T18:00:00+02:00")
    assert client.post(url, headers=p1, json={"stars": 5}).status_code == 403  # not finished yet

    frozen["now"] = NOW + timedelta(hours=12)  # 20:00, both sessions are over
    assert client.post(url, headers=p1, json={"stars": 5, "comment": "Great drills"}).status_code == 201
    assert client.post(url, headers=p2, json={"stars": 4}).status_code == 201
    card = client.get("/coaches").json()[0]
    assert card["rating_avg"] == 4.5 and card["rating_count"] == 2

    # rating again replaces the old review
    client.post(url, headers=p2, json={"stars": 2})
    card = client.get("/coaches").json()[0]
    assert card["rating_avg"] == 3.5 and card["rating_count"] == 2

    reviews = client.get(url).json()
    assert [(r["stars"], r["author_name"]) for r in reviews] == [(2, "Sara"), (5, "Sara")]
    assert client.get(f"/coaches/{coach['id']}").json()["recent_reviews"][1]["comment"] == "Great drills"
    assert client.post(url, headers=p1, json={"stars": 6}).status_code == 422


def test_unpaid_or_cancelled_session_cannot_review(client, coach, players, frozen):
    p1, _ = players
    book_coach(client, p1, coach["id"])  # never paid
    frozen["now"] = NOW + timedelta(hours=12)
    assert client.post(f"/coaches/{coach['id']}/reviews", headers=p1, json={"stars": 1}).status_code == 403


def test_best_rated_first(client, coach, players, frozen, court):
    register(client, email="coach2@example.com", role="coach")
    c2h = bearer(client, email="coach2@example.com")
    club_id = court["club_id"]
    client.put("/my/coach-profile", headers=c2h, json={"price_per_hour_piasters": 40000, "club_ids": [club_id]})
    client.put("/my/coach-profile/availability", headers=c2h,
               json={"windows": [{"club_id": club_id, "weekday": 1, "starts_at": "16:00", "ends_at": "20:00"}]})
    c2 = client.get("/my/coach-profile", headers=c2h).json()["id"]

    p1, _ = players
    paid_session(client, p1, c2)
    frozen["now"] = NOW + timedelta(hours=12)
    client.post(f"/coaches/{c2}/reviews", headers=p1, json={"stars": 4})
    ids = [c["id"] for c in client.get("/coaches").json()]
    assert ids == [c2, coach["id"]]  # rated before unrated
    assert [c["id"] for c in client.get("/coaches", params={"min_rating": 4}).json()] == [c2]
