from tests.conftest import login, register


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "app": "Padelak"}


def test_register_creates_player_with_defaults(client):
    r = register(client, email="Sara@Example.com", gender="female")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "sara@example.com"
    assert body["role"] == "player"
    assert body["rating"] == 1.0
    assert body["matches_played"] == 0
    assert "password" not in body and "password_hash" not in body


def test_court_owner_and_coach_can_sign_up(client):
    assert register(client, email="owner@x.com", role="court_owner").json()["role"] == "court_owner"
    assert register(client, email="coach@x.com", role="coach").json()["role"] == "coach"


def test_cannot_sign_up_as_admin(client):
    assert register(client, role="admin").status_code == 422


def test_duplicate_email_rejected_case_insensitive(client):
    register(client)
    assert register(client, email="SARA@example.com").status_code == 409


def test_short_password_rejected(client):
    assert register(client, password="123").status_code == 422


def test_login_success_and_failures(client):
    register(client)
    r = login(client, email="SARA@example.com")
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"
    assert login(client, password="wrong-pass").status_code == 401
    assert login(client, email="nobody@example.com").status_code == 401
