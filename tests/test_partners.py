from datetime import timedelta

import pytest

from tests.helpers import DOWNTOWN, NOW, make_club

HERE = {"lat": 30.05, "lng": 31.24}  # ~1 km from downtown


@pytest.fixture
def people(make_player):
    return {
        "mona": make_player("mona@x.com", "Mona", "female", 4.2, {"lat": 30.06, "lng": 31.25}),
        "laila": make_player("laila@x.com", "Laila", "female", 4.6, {"lat": 30.10, "lng": 31.30}),
        "ali": make_player("ali@x.com", "Ali", "male", 3.0),
        "omar": make_player("omar@x.com", "Omar", "male", 5.5),
        "hidden": make_player("hidden@x.com", "Hidden", "female", 4.0, open_to_play=False),
    }


def game(client, h, **body):
    return client.post("/partners/games", headers=h, json={"category": "mixed", **body})


# ---------- finding players ----------


def test_find_players_opt_in_and_sorted_by_distance(client, people):
    me = people["ali"]["h"]
    r = client.get("/partners/players", headers=me, params={"category": "women", **HERE}).json()
    assert [(p["name"], p["distance_km"]) for p in r] == [("Mona", 1.5), ("Laila", 8.0)]
    assert "latitude" not in r[0] and "email" not in r[0]  # exact location and email stay private

    everyone = [p["name"] for p in client.get("/partners/players", headers=me).json()]
    assert "Hidden" not in everyone and "Ali" not in everyone  # not opted in / yourself
    assert set(everyone) == {"Mona", "Laila", "Omar"}

    men = client.get("/partners/players", headers=people["mona"]["h"], params={"category": "men"}).json()
    assert {p["name"] for p in men} == {"Ali", "Omar"}

    near = client.get("/partners/players", headers=me, params={**HERE, "radius_km": 5}).json()
    assert "Laila" not in [p["name"] for p in near]
    strong = client.get("/partners/players", headers=me, params={"min_rating": 4.5}).json()
    assert {p["name"] for p in strong} == {"Laila", "Omar"}


def test_requires_login(client):
    assert client.get("/partners/players").status_code == 401


# ---------- games ----------


def test_post_and_join_mixed_game(client, people, owner, frozen):
    club = make_club(client, owner)
    r = game(client, people["mona"]["h"], club_id=club["id"], starts_at="2026-12-03T19:00:00+02:00", note="Friendly")
    assert r.status_code == 201
    g = r.json()
    assert g["needs"] == 3 and g["club"]["name"] == "Downtown Padel" and g["can_join"] is False  # creator's view

    listing = client.get("/partners/games", headers=people["ali"]["h"], params=HERE).json()
    assert listing[0]["id"] == g["id"] and listing[0]["can_join"] is True and listing[0]["distance_km"] == 0.7

    assert client.post(f"/partners/games/{g['id']}/join", headers=people["ali"]["h"]).json()["needs"] == 2
    assert client.post(f"/partners/games/{g['id']}/join", headers=people["laila"]["h"]).json()["needs"] == 1
    # mixed = 2 women + 2 men, so a third woman can't join
    third_woman = client.get(f"/partners/games/{g['id']}", headers=people["hidden"]["h"]).json()
    assert third_woman["can_join"] is False and "enough women" in third_woman["why_not"]

    full = client.post(f"/partners/games/{g['id']}/join", headers=people["omar"]["h"]).json()
    assert full["status"] == "full" and full["needs"] == 0
    assert [p["name"] for p in full["players"]] == ["Mona", "Ali", "Laila", "Omar"]
    assert client.get("/partners/games", headers=people["ali"]["h"]).json() == []  # full games aren't listed

    # someone leaves -> open again
    again = client.post(f"/partners/games/{g['id']}/leave", headers=people["omar"]["h"]).json()
    assert again["status"] == "open" and again["needs"] == 1


def test_womens_game_rules(client, people):
    assert game(client, people["ali"]["h"], category="women").status_code == 422  # men can't post women's games
    g = game(client, people["mona"]["h"], category="women", spots_total=2).json()
    r = client.post(f"/partners/games/{g['id']}/join", headers=people["ali"]["h"])
    assert r.status_code == 409 and "women only" in r.json()["detail"]
    assert client.post(f"/partners/games/{g['id']}/join", headers=people["laila"]["h"]).json()["status"] == "full"


def test_rating_range(client, people):
    g = game(client, people["omar"]["h"], category="friends", min_rating=4.0, max_rating=6.0).json()
    r = client.post(f"/partners/games/{g['id']}/join", headers=people["ali"]["h"])  # rating 3.0
    assert r.status_code == 409 and "4.0 and up" in r.json()["detail"]
    assert client.post(f"/partners/games/{g['id']}/join", headers=people["laila"]["h"]).status_code == 200
    assert game(client, people["omar"]["h"], category="friends", min_rating=5, max_rating=4).status_code == 422


def test_filters_and_past_games(client, people, frozen):
    game(client, people["mona"]["h"], category="women", mode="tournament")
    game(client, people["ali"]["h"], category="friends", starts_at="2026-12-01T10:00:00+02:00")
    h = people["omar"]["h"]
    assert len(client.get("/partners/games", headers=h, params={"mode": "tournament"}).json()) == 1
    assert len(client.get("/partners/games", headers=h, params={"category": "friends"}).json()) == 1
    frozen["now"] = NOW + timedelta(hours=3)  # 11:00, the friends game has started
    assert [g["category"] for g in client.get("/partners/games", headers=h).json()] == ["women"]


def test_cannot_post_game_in_the_past(client, people, frozen):
    assert game(client, people["mona"]["h"], starts_at="2026-12-01T07:00:00+02:00").status_code == 422


def test_creator_cancels(client, people):
    g = game(client, people["mona"]["h"]).json()
    assert client.post(f"/partners/games/{g['id']}/leave", headers=people["mona"]["h"]).status_code == 409
    assert client.post(f"/partners/games/{g['id']}/cancel", headers=people["ali"]["h"]).status_code == 404
    assert client.post(f"/partners/games/{g['id']}/cancel", headers=people["mona"]["h"]).json()["status"] == "cancelled"
    assert client.post(f"/partners/games/{g['id']}/join", headers=people["ali"]["h"]).status_code == 409


def test_my_games(client, people):
    g = game(client, people["mona"]["h"]).json()
    client.post(f"/partners/games/{g['id']}/join", headers=people["ali"]["h"])
    assert [x["id"] for x in client.get("/me/games", headers=people["ali"]["h"]).json()] == [g["id"]]
    assert client.get("/me/games", headers=people["omar"]["h"]).json() == []


# ---------- invitations ----------


def test_invite_to_game_and_accept(client, people):
    mona, ali = people["mona"], people["ali"]
    g = game(client, mona["h"]).json()
    inv = client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"], "game_id": g["id"], "message": "Join us?"})
    assert inv.status_code == 201
    assert client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"], "game_id": g["id"]}).status_code == 409

    inbox = client.get("/me/invitations", headers=ali["h"]).json()
    assert [(i["from_user"]["name"], i["message"]) for i in inbox] == [("Mona", "Join us?")]
    accepted = client.post(f"/invitations/{inbox[0]['id']}/accept", headers=ali["h"]).json()
    assert accepted["status"] == "accepted"
    assert [p["name"] for p in client.get(f"/partners/games/{g['id']}", headers=ali["h"]).json()["players"]] == ["Mona", "Ali"]
    assert client.get("/me/invitations", headers=ali["h"]).json() == []  # nothing pending
    sent = client.get("/me/invitations", headers=mona["h"], params={"box": "sent", "pending_only": False}).json()
    assert sent[0]["status"] == "accepted"


def test_invite_rules(client, people):
    mona, ali, omar, hidden = people["mona"], people["ali"], people["omar"], people["hidden"]
    assert client.post("/invitations", headers=mona["h"], json={"to_user_id": mona["id"]}).status_code == 422
    assert client.post("/invitations", headers=mona["h"], json={"to_user_id": hidden["id"]}).status_code == 404  # not open to play
    g = game(client, mona["h"], category="women").json()
    r = client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"], "game_id": g["id"]})
    assert r.status_code == 409 and "can't join" in r.json()["detail"]
    r = client.post("/invitations", headers=omar["h"], json={"to_user_id": ali["id"], "game_id": g["id"]})
    assert r.status_code == 403  # not in that game


def test_decline_and_cancel(client, people):
    mona, ali = people["mona"], people["ali"]
    inv = client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"]}).json()
    assert client.post(f"/invitations/{inv['id']}/accept", headers=mona["h"]).status_code == 404  # only the recipient
    assert client.post(f"/invitations/{inv['id']}/decline", headers=ali["h"]).json()["status"] == "declined"
    assert client.post(f"/invitations/{inv['id']}/cancel", headers=mona["h"]).status_code == 409

    inv2 = client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"]}).json()
    assert client.post(f"/invitations/{inv2['id']}/cancel", headers=mona["h"]).json()["status"] == "cancelled"


def test_accept_fails_if_game_filled_up(client, people):
    mona, ali, omar = people["mona"], people["ali"], people["omar"]
    g = game(client, mona["h"], category="friends", spots_total=2).json()
    inv = client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"], "game_id": g["id"]}).json()
    client.post(f"/partners/games/{g['id']}/join", headers=omar["h"])  # takes the last spot
    r = client.post(f"/invitations/{inv['id']}/accept", headers=ali["h"])
    assert r.status_code == 409
    assert client.get("/me/invitations", headers=ali["h"]).json()[0]["status"] == "pending"


def test_cancelling_game_cancels_its_invitations(client, people):
    mona, ali = people["mona"], people["ali"]
    g = game(client, mona["h"]).json()
    client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"], "game_id": g["id"]})
    client.post(f"/partners/games/{g['id']}/cancel", headers=mona["h"])
    assert client.get("/me/invitations", headers=ali["h"]).json() == []


def test_open_to_play_on_profile(client, people):
    me = client.get("/me", headers=people["hidden"]["h"]).json()
    assert me["open_to_play"] is False
    r = client.patch("/me", headers=people["hidden"]["h"], json={"open_to_play": None})
    assert r.json()["open_to_play"] is False  # null is ignored, not stored
