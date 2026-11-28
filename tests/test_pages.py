import shutil

import pytest

from app.core.config import settings
from app.services import page_media, storage

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100


@pytest.fixture(autouse=True)
def clean_pages_folder():
    pages = settings.media_dir / "pages"
    shutil.rmtree(pages, ignore_errors=True)
    pages.mkdir(parents=True)
    yield pages
    shutil.rmtree(pages, ignore_errors=True)


def put(folder, name, data=PNG):
    path = settings.media_dir / "pages" / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_sync_registers_files_in_name_order(client, session_factory):
    put("home", "2-front-page-also.mp4", MP4)
    put("home", "1-front-page.mp4", MP4)
    put("shop", "shop-page.jpeg")
    put("shop", "notes.txt", b"hi")
    put("not-a-page", "x.png")

    with session_factory() as db:
        report = page_media.sync_from_folders(db)
    assert len(report.added) == 3
    assert any("notes.txt" in s for s in report.skipped)
    assert any("not-a-page" in s for s in report.skipped)

    home = client.get("/pages/home/media").json()
    assert home["fallback"] is False
    assert [i["title"] for i in home["items"]] == ["Front page", "Front page also"]
    assert all(i["kind"] == "video" for i in home["items"])

    # files are actually served
    assert client.get(home["items"][0]["url"]).content == MP4

    # running again changes nothing
    with session_factory() as db:
        again = page_media.sync_from_folders(db)
    assert again.added == [] and again.removed == []


def test_sync_removes_rows_for_deleted_files(client, session_factory):
    f = put("courts", "courts-page.jpeg")
    with session_factory() as db:
        page_media.sync_from_folders(db)
    f.unlink()
    with session_factory() as db:
        report = page_media.sync_from_folders(db)
    assert len(report.removed) == 1


def test_page_without_media_falls_back_to_general(client, session_factory):
    put("general", "others.mp4", MP4)
    with session_factory() as db:
        page_media.sync_from_folders(db)

    r = client.get("/pages/coaches/media").json()
    assert r["fallback"] is True
    assert r["items"][0]["page"] == "general"

    # the logo never falls back to random media
    assert client.get("/pages/branding/media").json()["items"] == []


def test_all_pages_grouped(client, session_factory):
    put("branding", "logo.jpeg")
    with session_factory() as db:
        page_media.sync_from_folders(db)
    body = client.get("/pages").json()
    assert set(body) >= {"home", "shop", "branding", "general"}
    assert body["branding"][0]["title"] == "Logo"


def test_unknown_page_rejected(client):
    assert client.get("/pages/nope/media").status_code == 422


def test_admin_upload_update_delete(client, admin_headers):
    r = client.post(
        "/admin/pages/shop/media",
        headers=admin_headers,
        files={"file": ("promo.mp4", MP4, "video/mp4")},
        data={"title": "Shop promo", "sort_order": "5"},
    )
    assert r.status_code == 201
    item = r.json()
    assert item["kind"] == "video" and item["page"] == "shop"
    assert storage.media_file_exists(item["url"])

    r = client.patch(
        f"/admin/pages/media/{item['id']}", headers=admin_headers, json={"is_active": False}
    )
    assert r.status_code == 200
    assert client.get("/pages/shop/media").json()["items"] == []

    assert client.delete(f"/admin/pages/media/{item['id']}", headers=admin_headers).status_code == 204
    assert not storage.media_file_exists(item["url"])
    assert client.delete(f"/admin/pages/media/{item['id']}", headers=admin_headers).status_code == 404


def test_non_admin_cannot_manage_page_media(client, auth_headers):
    r = client.post(
        "/admin/pages/home/media",
        headers=auth_headers,
        files={"file": ("a.png", PNG, "image/png")},
    )
    assert r.status_code == 403
    assert client.post("/admin/pages/home/media", files={"file": ("a.png", PNG, "image/png")}).status_code == 401


def test_admin_upload_rejects_fake_video(client, admin_headers):
    r = client.post(
        "/admin/pages/home/media",
        headers=admin_headers,
        files={"file": ("a.mp4", b"<html>not a video</html>", "video/mp4")},
    )
    assert r.status_code == 415
