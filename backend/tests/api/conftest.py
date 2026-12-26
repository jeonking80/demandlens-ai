import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.db import app_engine
from app.main import app

ACCOUNTS = {"staff": "staff-password-1", "admin": "admin-password-1"}


@pytest.fixture
def settings(tmp_path):
    return Settings(staff_username="staff", staff_password=ACCOUNTS["staff"], admin_username="admin",
                    admin_password=ACCOUNTS["admin"], session_secret="s" * 32, data_dir=tmp_path, model_dir=tmp_path)


@pytest.fixture
def client(settings, db_engine, clean_db):
    """로그인하지 않은 접속."""
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[app_engine] = lambda: db_engine
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def login(client):
    def as_user(name):
        session = TestClient(app)
        response = session.post("/api/auth/login", json={"username": name, "password": ACCOUNTS[name]})
        assert response.status_code == 200
        return session

    return as_user
