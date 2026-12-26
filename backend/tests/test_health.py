import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.config import Settings, get_settings
from app.db import app_engine
from app.main import app

CLOSED = "http://127.0.0.1:9"  # 아무도 쓰지 않는 포트
SECRETS = {"gemini_api_key": "gemini-secret-123", "db_password": "db-secret-456", "db_ro_password": "ro-secret-789"}


@pytest.fixture
def health():
    def call(**overrides):
        settings = Settings(**{"local_llm_router_url": CLOSED, "local_llm_coder_url": CLOSED, **SECRETS, **overrides})
        app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(app).get("/api/health")

    yield call
    app.dependency_overrides.clear()


@pytest.fixture
def llm_server():
    servers = []

    def start(status):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status if self.path == "/health" else 404)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_db_ok_and_llm_down(health):
    response = health()
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok", "router": "down", "coder": "down", "gemini": "configured"}


def test_llm_is_ok_only_when_ready(health, llm_server):
    body = health(local_llm_router_url=llm_server(200) + "/", local_llm_coder_url=llm_server(503)).json()
    assert (body["router"], body["coder"]) == ("ok", "down")  # 503은 모델을 불러오는 중


def test_gemini_without_key(health):
    assert health(gemini_api_key="").json()["gemini"] == "not_configured"


def test_db_down_is_503(health):
    app.dependency_overrides[app_engine] = lambda: create_engine("postgresql+psycopg://u:db-secret-456@127.0.0.1:9/x")
    response = health()
    assert response.status_code == 503
    assert response.json()["db"] == "down"
    assert "secret" not in response.text


def test_no_secret_in_response(health):
    text = health().text
    assert not [value for value in SECRETS.values() if value in text]
