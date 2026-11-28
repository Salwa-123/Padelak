from pathlib import Path

from app.core.config import settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100


def test_me_requires_token(client):
    assert client.get("/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.get("/me", headers=bad).status_code == 401


def test_get_me(client, auth_headers):
    r = client.get("/me", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["name"] == "Sara"


def test_update_profile(client, auth_headers):
    r = client.patch(
        "/me",
        headers=auth_headers,
        json={"city": "Cairo", "latitude": 30.04, "longitude": 31.24, "name": " Sara A "},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["city"] == "Cairo"
    assert body["name"] == "Sara A"
    assert body["latitude"] == 30.04


def test_user_cannot_change_own_rating_or_role(client, auth_headers):
    r = client.patch("/me", headers=auth_headers, json={"rating": 7, "role": "admin"})
    assert r.status_code == 200
    assert r.json()["rating"] == 1.0
    assert r.json()["role"] == "player"


def test_invalid_coordinates_rejected(client, auth_headers):
    assert client.patch("/me", headers=auth_headers, json={"latitude": 200}).status_code == 422


def test_photo_upload_replaces_old_photo(client, auth_headers):
    r1 = client.post("/me/photo", headers=auth_headers, files={"file": ("a.png", PNG, "image/png")})
    assert r1.status_code == 200
    url1 = r1.json()["photo_url"]
    assert url1.startswith("/media/users/") and url1.endswith(".png")
    assert client.get(url1).content == PNG

    r2 = client.post("/me/photo", headers=auth_headers, files={"file": ("b.jpg", JPEG, "image/jpeg")})
    url2 = r2.json()["photo_url"]
    assert url2.endswith(".jpg")
    old_file = Path(settings.media_dir) / url1.removeprefix("/media/")
    assert not old_file.exists()


def test_photo_rejects_wrong_type_and_fake_content(client, auth_headers):
    r = client.post("/me/photo", headers=auth_headers, files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 415
    r = client.post("/me/photo", headers=auth_headers, files={"file": ("a.png", b"<html>", "image/png")})
    assert r.status_code == 415


def test_photo_too_large(client, auth_headers):
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (settings.max_photo_mb * 1024 * 1024 + 1)
    r = client.post("/me/photo", headers=auth_headers, files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 413
