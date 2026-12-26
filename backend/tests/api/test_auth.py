import re

import pytest
from fastapi.testclient import TestClient

from app.auth import COOKIE
from app.config import get_settings
from app.main import app

ADMIN = [(method.upper(), re.sub(r"\{\w+\}", "1", path))
         for path, methods in app.openapi()["paths"].items() if path.startswith("/api/admin/") for method in methods]


PUBLIC = {"/api/auth/login", "/api/auth/logout", "/api/health"}
SIGNED_IN = [(method.upper(), re.sub(r"\{\w+\}", "1", path)) for path, methods in app.openapi()["paths"].items()
             if path not in PUBLIC and not path.startswith("/api/admin/") for method in methods]


def code(response):
    return response.status_code, response.json()["error"]["code"]


def test_admin_routes_were_collected():
    assert ("POST", "/api/admin/imports") in ADMIN
    assert ("GET", "/api/admin/imports/1") in ADMIN
    assert ("GET", "/api/dashboard") in SIGNED_IN


@pytest.mark.parametrize("method,path", ADMIN)
def test_admin_api_needs_an_admin(client, login, method, path):
    assert code(client.request(method, path)) == (401, "UNAUTHENTICATED")
    assert code(login("staff").request(method, path)) == (403, "FORBIDDEN")
    assert login("admin").request(method, path).status_code not in (401, 403)


@pytest.mark.parametrize("method,path", SIGNED_IN)
def test_other_api_needs_a_login(client, login, method, path):
    assert code(client.request(method, path)) == (401, "UNAUTHENTICATED")
    assert login("staff").request(method, path).status_code not in (401, 403)


def test_login_me_logout(client, login):
    assert code(client.get("/api/auth/me")) == (401, "UNAUTHENTICATED")
    staff = login("staff")
    assert staff.get("/api/auth/me").json() == {"username": "staff", "role": "staff"}
    assert login("admin").get("/api/auth/me").json() == {"username": "admin", "role": "admin"}
    assert staff.post("/api/auth/logout").status_code == 204
    assert code(staff.get("/api/auth/me")) == (401, "UNAUTHENTICATED")


@pytest.mark.parametrize("username,password", [("staff", "wrong"), ("nobody", "staff-password-1"),
                                               ("staff", "admin-password-1"), ("관리자", "비밀번호"), ("", "")])
def test_wrong_credentials_look_the_same(client, username, password):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert code(response) == (401, "INVALID_CREDENTIALS")
    assert "set-cookie" not in response.headers


def test_cookie_is_not_readable_by_scripts(client):
    response = client.post("/api/auth/login", json={"username": "staff", "password": "staff-password-1"})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert "password" not in cookie


def test_forged_or_expired_cookies_are_rejected(client, login, settings, monkeypatch):
    token = login("admin").cookies[COOKIE]

    def me(value):
        return TestClient(app, cookies={COOKIE: value}).get("/api/auth/me").status_code

    assert me(token) == 200
    assert me(token[:-2] + ("AA" if token[-2:] != "AA" else "BB")) == 401
    assert me("admin") == 401

    other = settings.model_copy(update={"session_secret": type(settings.session_secret)("x" * 32)})
    app.dependency_overrides[get_settings] = lambda: other
    assert me(token) == 401
    app.dependency_overrides[get_settings] = lambda: settings

    monkeypatch.setattr("app.auth.SESSION_SECONDS", -1)
    assert me(token) == 401
