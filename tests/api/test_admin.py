import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(patched_db):
    with TestClient(app) as test_client:
        yield test_client


def _login(client, password="admin-pass", follow=False):
    return client.post("/login", data={"password": password}, follow_redirects=follow)


def test_login_page(client):
    response = client.get("/login")
    assert response.status_code == 200


def test_login_redirects_without_cookie(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/login"


def test_login_rejects_wrong_password(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    from app.config import get_settings

    get_settings.cache_clear()
    response = client.post("/login", data={"password": "nope"}, follow_redirects=False)
    assert response.status_code == 401


def test_login_sets_cookie(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    from app.config import get_settings

    get_settings.cache_clear()
    response = client.post("/login", data={"password": "admin-pass"}, follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/admin"
    assert "admin_session" in response.cookies


def test_upload_requires_admin(client):
    response = client.post("/admin/accounts/upload", files={"file": ("bundle.zip", b"x")})
    assert response.status_code == 401


def test_admin_upload_zip_creates_units(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    from app.config import get_settings

    get_settings.cache_clear()
    client.post("/login", data={"password": "admin-pass"}, follow_redirects=False)

    from tests.fixtures.session_file import make_bundle_zip, make_session_file

    data = make_bundle_zip(make_session_file(tmp_path))
    response = client.post(
        "/admin/accounts/upload",
        files={"file": ("bundle.zip", data, "application/zip")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["count"] == 1
    assert body["created"][0]["phone"] == "+14788884439"
