import os
import tempfile

# Must be set before the app is imported, so tests never touch the real
# database or media folder.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["MEDIA_DIR"] = tempfile.mkdtemp(prefix="padelak-test-media-")
os.environ["BCRYPT_ROUNDS"] = "4"  # fast hashing in tests only

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models.user import Role
from app.services.users import get_by_email


# Set TEST_DATABASE_URL to run the whole suite against PostgreSQL, e.g.
#   docker compose up -d db
#   $env:TEST_DATABASE_URL = "postgresql+psycopg://padelak:padelak@localhost:5432/padelak_test"
# (use an empty, throwaway database: every table is dropped between tests).
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def session_factory():
    if TEST_DATABASE_URL:
        engine = create_engine(TEST_DATABASE_URL)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    if TEST_DATABASE_URL:
        Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(session_factory):
    from app.routers.auth import login_limiter

    login_limiter.clear()

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register(client, email="sara@example.com", password="secret123", **extra):
    body = {"name": "Sara", "email": email, "password": password, **extra}
    return client.post("/auth/register", json=body)


def login(client, email="sara@example.com", password="secret123"):
    return client.post("/auth/login", data={"username": email, "password": password})


def bearer(client, email="sara@example.com"):
    return {"Authorization": f"Bearer {login(client, email=email).json()['access_token']}"}


@pytest.fixture
def auth_headers(client):
    register(client)
    return bearer(client)


@pytest.fixture
def frozen(monkeypatch):
    """Freezes the app clock at helpers.NOW. Change frozen["now"] to move time."""
    from app.core import clock
    from tests.helpers import NOW

    state = {"now": NOW}
    monkeypatch.setattr(clock, "now", lambda: state["now"])
    return state


@pytest.fixture
def owner(client):
    register(client, email="owner@example.com", role="court_owner")
    return bearer(client, email="owner@example.com")


@pytest.fixture
def players(client):
    register(client, email="p1@example.com")
    register(client, email="p2@example.com")
    return bearer(client, email="p1@example.com"), bearer(client, email="p2@example.com")


@pytest.fixture
def court(client, owner, frozen):
    from tests.helpers import make_club, make_court

    club = make_club(client, owner)
    return make_court(client, owner, club["id"])


@pytest.fixture
def make_player(client, session_factory):
    """Creates a player who is open to play, with gender, rating and location.
    Returns {"h": auth headers, "id": user id}."""
    from app.models import User
    from tests.helpers import DOWNTOWN

    def _make(email, name, gender, rating=3.0, where=DOWNTOWN, open_to_play=True):
        register(client, email=email, gender=gender)
        h = bearer(client, email=email)
        body = {"name": name, "open_to_play": open_to_play}
        if where:
            body |= {"latitude": where["lat"], "longitude": where["lng"]}
        client.patch("/me", headers=h, json=body)
        with session_factory() as db:
            u = db.query(User).filter_by(email=email).one()
            u.rating = rating
            db.commit()
            uid = u.id
        return {"h": h, "id": uid}

    return _make


@pytest.fixture
def admin_headers(client, session_factory):
    register(client, email="admin@example.com")
    with session_factory() as db:
        get_by_email(db, "admin@example.com").role = Role.admin
        db.commit()
    return bearer(client, email="admin@example.com")
