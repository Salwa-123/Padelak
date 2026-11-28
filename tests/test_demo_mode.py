"""Rules that only apply on the public live demo (ENVIRONMENT=demo)."""

import pytest

from app.core.config import settings
from tests.conftest import login, register

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(settings, "environment", "demo")


def test_meta_reports_mode(client, demo):
    assert client.get("/meta").json() == {"app": "Padelak", "environment": "demo", "demo": True}


def test_meta_in_development(client):
    assert client.get("/meta").json()["demo"] is False


def test_no_photo_uploads_in_demo(client, auth_headers, demo):
    r = client.post("/me/photo", headers=auth_headers, files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 403


def test_demo_accounts_cannot_be_locked(client, demo):
    register(client, email="player1@padelak.dev")
    for _ in range(15):
        assert login(client, email="player1@padelak.dev", password="wrong-pass").status_code == 401
    assert login(client, email="player1@padelak.dev").status_code == 200


def test_other_accounts_still_locked_in_demo(client, demo):
    register(client)
    for _ in range(10):
        login(client, password="wrong-pass")
    assert login(client).status_code == 429


def test_demo_accounts_lockable_outside_demo(client):
    register(client, email="player1@padelak.dev")
    for _ in range(10):
        login(client, email="player1@padelak.dev", password="wrong-pass")
    assert login(client, email="player1@padelak.dev").status_code == 429
