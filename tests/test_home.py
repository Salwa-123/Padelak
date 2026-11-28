from datetime import timedelta

from tests.conftest import login, register
from tests.helpers import NOW, add_card, book, pay

HERE = {"lat": 30.05, "lng": 31.24}


def checkout(client, headers, kind, ref_id):
    return client.post("/checkout", headers=headers, json={"items": [{"kind": kind, "id": ref_id}]}).json()


def paid_booking(client, headers, court_id, starts_at):
    r = book(client, headers, court_id, starts_at).json()
    assert pay(client, headers, checkout(client, headers, "court_reservation", r["id"])["id"]).json()["status"] == "paid"
    return r


# ---------- home ----------


def test_home_for_new_player(client, auth_headers):
    h = client.get("/home", headers=auth_headers)
    assert h.status_code == 200
    body = h.json()
    assert body["greeting"] == "Hi Sara! Ready to play?"
    assert body["player"]["rating"] == 1.0 and body["player"]["matches_played"] == 0
    assert body["next_match"] is None and body["featured_tournament"] is None
    assert body["to_do"] == {"unpaid_bookings": 0, "tournament_payments_due": 0, "pending_invitations": 0, "cart_items": 0}
    assert set(body["media"]) == {"logo_url", "items"}


def test_home_next_match_and_to_do(client, court, players, frozen):
    p1, _ = players
    r = book(client, p1, court["id"], "2026-12-05T19:00:00+02:00").json()  # Saturday 7 PM, not paid yet

    body = client.get("/home", headers=p1, params=HERE).json()
    nm = body["next_match"]
    assert nm == {
        "kind": "court", "ref_id": r["id"], "title": "Court A", "starts_at": "2026-12-05T19:00:00+02:00",
        "place": "Downtown Padel", "distance_km": 0.7, "needs_payment": True,
    }
    assert body["to_do"]["unpaid_bookings"] == 1

    add_card(client, p1)
    pay(client, p1, checkout(client, p1, "court_reservation", r["id"])["id"])
    body = client.get("/home", headers=p1).json()
    assert body["next_match"]["needs_payment"] is False and body["to_do"]["unpaid_bookings"] == 0

    # an earlier booking becomes the next match
    book(client, p1, court["id"], "2026-12-02T10:00:00+02:00")
    assert client.get("/home", headers=p1).json()["next_match"]["starts_at"] == "2026-12-02T10:00:00+02:00"


def test_home_featured_tournament_and_invites(client, admin_headers, make_player, frozen):
    client.post("/admin/tournaments", headers=admin_headers, json={
        "name": "Winter Cup", "starts_at": "2026-12-20T10:00:00+02:00",
        "registration_closes_at": "2026-12-18T23:00:00+02:00", "max_teams": 8,
        "price_per_player_piasters": 50000, "prize_description": "Prize pool + trophies",
    })
    mona = make_player("mona@x.com", "Mona", "female")
    ali = make_player("ali@x.com", "Ali", "male")
    client.post("/invitations", headers=mona["h"], json={"to_user_id": ali["id"]})
    body = client.get("/home", headers=ali["h"]).json()
    assert body["featured_tournament"]["name"] == "Winter Cup"
    assert body["to_do"]["pending_invitations"] == 1


def test_matches_played_counts_finished_matches(client, court, players, frozen):
    p1, _ = players
    add_card(client, p1)
    paid_booking(client, p1, court["id"], "2026-12-01T10:00:00+02:00")
    paid_booking(client, p1, court["id"], "2026-12-03T10:00:00+02:00")
    book(client, p1, court["id"], "2026-12-01T12:00:00+02:00")  # never paid: doesn't count
    assert client.get("/me", headers=p1).json()["matches_played"] == 0

    frozen["now"] = NOW + timedelta(hours=6)  # 14:00: the first match is over
    assert client.get("/me", headers=p1).json()["matches_played"] == 1
    assert client.get("/home", headers=p1).json()["player"]["matches_played"] == 1


# ---------- search ----------


def test_search(client, court, admin_headers, players):
    client.post("/admin/shop/products", headers=admin_headers, json={
        "category": "rackets", "name": "Downtown Special Racket", "price_piasters": 100,
        "variants": [{"label": "Standard", "stock": 1}],
    })
    res = client.get("/search", params={"q": "downtown", **HERE}).json()
    assert [c["club"]["name"] for c in res["courts"]] == ["Downtown Padel"]
    assert res["courts"][0]["distance_km"] == 0.7
    assert [p["name"] for p in res["products"]] == ["Downtown Special Racket"]
    assert res["coaches"] == [] and res["tournaments"] == []
    assert client.get("/search", params={"q": "cairo"}).json()["courts"][0]["name"] == "Court A"
    assert client.get("/search", params={"q": "x"}).status_code == 422


# ---------- court reviews ----------


def test_rate_court_after_playing(client, court, players, frozen):
    p1, p2 = players
    url = f"/courts/{court['id']}/reviews"
    assert client.post(url, headers=p1, json={"stars": 5}).status_code == 403

    add_card(client, p1)
    paid_booking(client, p1, court["id"], "2026-12-01T10:00:00+02:00")
    assert client.post(url, headers=p1, json={"stars": 5}).status_code == 403  # not played yet
    book(client, p2, court["id"], "2026-12-01T12:00:00+02:00")  # unpaid booking

    frozen["now"] = NOW + timedelta(hours=6)
    assert client.post(url, headers=p1, json={"stars": 4, "comment": "Great lights"}).status_code == 201
    assert client.post(url, headers=p2, json={"stars": 1}).status_code == 403  # never paid
    listing = client.get("/courts").json()[0]
    assert listing["rating_avg"] == 4.0 and listing["rating_count"] == 1
    assert client.get(f"/courts/{court['id']}").json()["rating_count"] == 1
    assert client.get(url).json()[0]["comment"] == "Great lights"
    assert client.get("/courts/999/reviews").status_code == 404


# ---------- going live ----------


def test_login_blocked_after_too_many_failures(client):
    register(client)
    register(client, email="other@example.com")
    for _ in range(10):
        assert login(client, password="wrong-pass").status_code == 401
    assert login(client).status_code == 429  # even the right password is blocked for now
    assert login(client, email="other@example.com").status_code == 200  # other accounts unaffected


def test_successful_login_resets_counter(client):
    register(client)
    for _ in range(9):
        login(client, password="wrong-pass")
    assert login(client).status_code == 200
    for _ in range(9):
        login(client, password="wrong-pass")
    assert login(client).status_code == 200


def test_test_web_app_is_served(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/app/"
    page = client.get("/app/")
    assert page.status_code == 200 and "<title>Padelak</title>" in page.text


def test_health_checks_database(client):
    assert client.get("/health").json() == {"status": "ok", "app": "Padelak"}
