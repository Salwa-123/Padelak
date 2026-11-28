from datetime import datetime, timedelta, timezone

import pytest

from app.models import RatingChange
from tests.helpers import NOW, add_card, pay

# NOW = Tue 1 Dec 2026 08:00 Cairo
WINTER_CUP = {
    "name": "Winter Cup",
    "starts_at": "2026-12-20T10:00:00+02:00",
    "registration_closes_at": "2026-12-18T23:00:00+02:00",
    "balance_due_at": "2026-12-19T23:00:00+02:00",
    "max_teams": 2,
    "price_per_player_piasters": 50000,  # 500 EGP each, of which 100 EGP deposit
    "prize_description": "Prize pool + trophies",
}
DURING = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)  # 12:00 Cairo on the day


def create(client, admin, **overrides):
    r = client.post("/admin/tournaments", headers=admin, json={**WINTER_CUP, **overrides})
    assert r.status_code == 201, r.text
    return r.json()


def register_team(client, captain, partner_id, tournament_id):
    return client.post(f"/tournaments/{tournament_id}/teams", headers=captain["h"], json={"partner_id": partner_id})


def checkout(client, headers, kind, team_id):
    return client.post("/checkout", headers=headers, json={"items": [{"kind": kind, "id": team_id}]})


def pay_for(client, who, kind, team_id):
    order = checkout(client, who["h"], kind, team_id)
    assert order.status_code == 201, order.text
    return pay(client, who["h"], order.json()["id"])


@pytest.fixture
def people(make_player, frozen):
    p = {
        "mona": make_player("mona@x.com", "Mona", "female", 4.2),
        "laila": make_player("laila@x.com", "Laila", "female", 6.9),
        "ali": make_player("ali@x.com", "Ali", "male", 4.0),
        "omar": make_player("omar@x.com", "Omar", "male", 5.0),
        "sara": make_player("sara@x.com", "Sara", "female", 3.0),
        "karim": make_player("karim@x.com", "Karim", "male", 3.5),
        "shy": make_player("shy@x.com", "Shy", "female", 3.0, open_to_play=False),
    }
    return p


@pytest.fixture
def cup(client, admin_headers, frozen):
    return create(client, admin_headers)


def registered_team(client, captain, partner, cup, balance=False):
    add_card(client, captain["h"])
    team = register_team(client, captain, partner["id"], cup["id"]).json()
    assert pay_for(client, captain, "tournament_deposit", team["id"]).json()["status"] == "paid"
    if balance:
        assert pay_for(client, captain, "tournament_balance", team["id"]).json()["status"] == "paid"
    return team


# ---------- admin ----------


def test_admin_creates_tournament(client, admin_headers, cup, players):
    assert cup["deposit_per_player_piasters"] == 10000  # 100 EGP default
    assert cup["starts_at"] == "2026-12-20T10:00:00+02:00"
    card = client.get("/tournaments").json()[0]
    assert card["name"] == "Winter Cup" and card["spots_left"] == 2 and card["registration_open"] is True
    p1, _ = players
    assert client.post("/admin/tournaments", headers=p1, json=WINTER_CUP).status_code == 403


@pytest.mark.parametrize(
    "bad",
    [
        {"price_per_player_piasters": 5000},  # less than the 100 EGP deposit
        {"registration_closes_at": "2026-12-21T10:00:00+02:00"},  # after the start
        {"min_rating": 5, "max_rating": 4},
    ],
)
def test_tournament_validation(client, admin_headers, bad):
    assert client.post("/admin/tournaments", headers=admin_headers, json={**WINTER_CUP, **bad}).status_code == 422


# ---------- registering & paying ----------


def test_join_with_partner_deposit_then_balance(client, cup, people):
    mona, ali = people["mona"], people["ali"]
    add_card(client, mona["h"])
    r = register_team(client, mona, ali["id"], cup["id"])
    assert r.status_code == 201
    team = r.json()
    assert team["status"] == "pending_deposit" and team["i_pay"] is True
    assert team["deposit_due_piasters"] == 20000  # 100 EGP x 2 players
    assert team["balance_due_piasters"] == 80000  # (500 - 100) x 2
    assert team["pay_deposit_by"] == "2026-12-01T08:15:00+02:00"

    partner_view = client.get("/me/tournaments", headers=ali["h"]).json()[0]
    assert partner_view["i_pay"] is False and partner_view["captain"]["name"] == "Mona"

    assert checkout(client, mona["h"], "tournament_balance", team["id"]).status_code == 409  # deposit first
    assert checkout(client, ali["h"], "tournament_deposit", team["id"]).status_code == 404  # captain pays

    order = checkout(client, mona["h"], "tournament_deposit", team["id"]).json()
    assert order["total_piasters"] == 20000
    assert order["items"][0]["description"] == "Winter Cup: deposit for 2 players (with Ali)"
    assert pay(client, mona["h"], order["id"]).json()["status"] == "paid"

    mine = client.get("/me/tournaments", headers=mona["h"]).json()[0]
    assert mine["status"] == "deposit_paid" and mine["deposit_due_piasters"] == 0 and mine["balance_due_piasters"] == 80000
    page = client.get(f"/tournaments/{cup['id']}").json()
    assert [[p["name"] for p in t["players"]] for t in page["teams"]] == [["Mona", "Ali"]]

    assert pay_for(client, mona, "tournament_balance", team["id"]).json()["total_piasters"] == 80000
    mine = client.get("/me/tournaments", headers=mona["h"]).json()[0]
    assert mine["status"] == "fully_paid" and mine["balance_due_piasters"] == 0
    assert checkout(client, mona["h"], "tournament_balance", team["id"]).status_code == 409


def test_balance_deadline(client, cup, people, frozen):
    team = registered_team(client, people["mona"], people["ali"], cup)
    frozen["now"] = datetime(2026, 12, 19, 22, 0, tzinfo=timezone.utc)  # 20 Dec 00:00 Cairo, after the deadline
    r = checkout(client, people["mona"]["h"], "tournament_balance", team["id"])
    assert r.status_code == 409 and "deadline" in r.json()["detail"]


def test_team_rules(client, admin_headers, cup, people):
    mona, ali, laila, shy = people["mona"], people["ali"], people["laila"], people["shy"]
    assert register_team(client, mona, mona["id"], cup["id"]).status_code == 422
    assert register_team(client, mona, shy["id"], cup["id"]).status_code == 404  # not open to play
    assert register_team(client, mona, ali["id"], cup["id"]).status_code == 201
    r = register_team(client, laila, ali["id"], cup["id"])  # Ali is already in a team
    assert r.status_code == 409 and "Ali is already registered" in r.json()["detail"]

    women = create(client, admin_headers, name="Ladies Cup", category="women")
    assert register_team(client, mona, ali["id"], women["id"]).status_code == 422
    assert register_team(client, mona, laila["id"], women["id"]).status_code == 201
    mixed = create(client, admin_headers, name="Mixed Cup", category="mixed")
    assert register_team(client, mona, laila["id"], mixed["id"]).status_code == 422
    pro = create(client, admin_headers, name="Pro Cup", min_rating=4.5)
    r = register_team(client, laila, people["omar"]["id"], pro["id"])
    assert r.status_code == 201
    r = register_team(client, mona, people["karim"]["id"], pro["id"])
    assert r.status_code == 422 and "Mona's rating" in r.json()["detail"]


def test_full_and_unpaid_spot_released(client, cup, people, frozen):
    register_team(client, people["mona"], people["ali"]["id"], cup["id"])
    register_team(client, people["laila"], people["omar"]["id"], cup["id"])
    r = register_team(client, people["sara"], people["karim"]["id"], cup["id"])
    assert r.status_code == 409 and "full" in r.json()["detail"]
    assert client.get("/tournaments").json()[0]["spots_left"] == 0

    frozen["now"] = NOW + timedelta(minutes=16)  # deposits never paid -> holds expire
    assert register_team(client, people["sara"], people["karim"]["id"], cup["id"]).status_code == 201
    assert client.get("/me/tournaments", headers=people["mona"]["h"]).json()[0]["status"] == "expired"
    # Mona and Ali are free to register again
    assert register_team(client, people["mona"], people["ali"]["id"], cup["id"]).status_code == 201


def test_registration_closes(client, cup, people, frozen):
    frozen["now"] = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)  # 23:30 Cairo on the 18th
    assert register_team(client, people["mona"], people["ali"]["id"], cup["id"]).status_code == 409
    assert client.get("/tournaments").json()[0]["registration_open"] is False


# ---------- withdrawing ----------


def test_withdraw_refunds_everything(client, cup, people, session_factory):
    mona, ali = people["mona"], people["ali"]
    team = registered_team(client, mona, ali, cup, balance=True)
    r = client.post(f"/tournament-teams/{team['id']}/withdraw", headers=ali["h"])  # partner can back out too
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    orders = client.get("/me/orders", headers=mona["h"]).json()
    assert {o["status"] for o in orders} == {"refunded"} and len(orders) == 2
    assert client.get("/tournaments").json()[0]["spots_left"] == 2
    assert client.post(f"/tournament-teams/{team['id']}/withdraw", headers=mona["h"]).status_code == 409
    assert client.post(f"/tournament-teams/{team['id']}/withdraw", headers=people["omar"]["h"]).status_code == 404


def test_no_withdraw_after_registration_closes(client, cup, people, frozen):
    team = registered_team(client, people["mona"], people["ali"], cup)
    frozen["now"] = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)
    assert client.post(f"/tournament-teams/{team['id']}/withdraw", headers=people["mona"]["h"]).status_code == 409


def test_admin_cancel_refunds_all_teams(client, admin_headers, cup, people):
    a = registered_team(client, people["mona"], people["ali"], cup, balance=True)
    b = registered_team(client, people["laila"], people["omar"], cup)
    r = client.post(f"/admin/tournaments/{cup['id']}/cancel", headers=admin_headers)
    assert r.json()["status"] == "cancelled"
    teams = client.get(f"/admin/tournaments/{cup['id']}/teams", headers=admin_headers).json()
    assert {t["id"]: t["status"] for t in teams} == {a["id"]: "cancelled", b["id"]: "cancelled"}
    assert {o["status"] for o in client.get("/me/orders", headers=people["mona"]["h"]).json()} == {"refunded"}
    assert {o["status"] for o in client.get("/me/orders", headers=people["laila"]["h"]).json()} == {"refunded"}


# ---------- results & ratings ----------


def test_results_raise_ratings(client, admin_headers, cup, people, frozen, session_factory):
    winners = registered_team(client, people["laila"], people["omar"], cup, balance=True)  # 6.9 and 5.0
    second = registered_team(client, people["mona"], people["ali"], cup)  # 4.2 and 4.0
    url = f"/admin/tournaments/{cup['id']}/results"
    body = {"first_team_id": winners["id"], "second_team_id": second["id"]}
    assert client.post(url, headers=admin_headers, json=body).status_code == 409  # hasn't started

    frozen["now"] = DURING
    assert client.post(url, headers=admin_headers, json={"first_team_id": winners["id"], "second_team_id": winners["id"]}).status_code == 422
    r = client.post(url, headers=admin_headers, json=body)
    assert r.status_code == 200
    result = r.json()
    assert result["status"] == "finished"
    assert [(p["place"], [x["name"] for x in p["players"]]) for p in result["podium"]] == [
        (1, ["Laila", "Omar"]),
        (2, ["Mona", "Ali"]),
    ]

    def rating(who):
        return client.get("/me", headers=people[who]["h"]).json()["rating"]

    assert rating("laila") == 7.0  # 6.9 + 0.3, capped at 7.0
    assert rating("omar") == 5.3
    assert rating("mona") == 4.4 and rating("ali") == 4.2
    assert rating("sara") == 3.0  # didn't play

    history = client.get("/me/rating-history", headers=people["omar"]["h"]).json()
    assert history == [{**history[0], "old_rating": 5.0, "new_rating": 5.3, "reason": "1st place in Winter Cup"}]

    winners_board = client.get("/tournaments/latest-winners").json()
    assert winners_board["tournament_name"] == "Winter Cup" and winners_board["podium"][0]["place"] == 1
    assert client.get("/tournaments", params={"which": "finished"}).json()[0]["name"] == "Winter Cup"

    assert client.post(url, headers=admin_headers, json=body).status_code == 409  # only once
    with session_factory() as db:
        assert db.query(RatingChange).count() == 4


def test_only_registered_teams_can_place(client, admin_headers, cup, people, frozen):
    unpaid = register_team(client, people["mona"], people["ali"]["id"], cup["id"]).json()
    frozen["now"] = DURING
    r = client.post(f"/admin/tournaments/{cup['id']}/results", headers=admin_headers, json={"first_team_id": unpaid["id"]})
    assert r.status_code == 422


def test_no_winners_yet(client):
    assert client.get("/tournaments/latest-winners").json() is None


# ---------- find a partner for a tournament ----------


def test_looking_for_tournament_partner(client, cup, people):
    r = client.post(
        "/partners/games",
        headers=people["mona"]["h"],
        json={"category": "friends", "spots_total": 2, "tournament_id": cup["id"], "note": "Need a partner for the Winter Cup"},
    )
    assert r.status_code == 201 and r.json()["mode"] == "tournament" and r.json()["tournament_id"] == cup["id"]
    found = client.get("/partners/games", headers=people["ali"]["h"], params={"tournament_id": cup["id"]}).json()
    assert [g["note"] for g in found] == ["Need a partner for the Winter Cup"]
