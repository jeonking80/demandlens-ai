import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import get_settings
from app.db import ro_engine
from app.main import app
from tests.api.conftest import client, login, settings  # noqa: F401
from tests.llm.conftest import fake_llm  # noqa: F401
from tests.llm.fake import ANSWER, Reply
from tests.ml.test_train import store


def answer(sql="", status="ok", **fields):
    """가짜 LLM의 답 하나."""
    delay_s = fields.pop("delay_s", 0)
    return Reply(content=json.dumps(ANSWER | {"sql": sql, "status": status} | fields), delay_s=delay_s)


@pytest.fixture
def ask(client, login, settings, fake_llm, db_engine, test_db_urls, weekly):  # noqa: F811
    """판매 데이터와 채택된 예측이 있는 서버에 질문한다. LLM의 답은 순서대로 정해 둔다."""
    store(db_engine, weekly)
    with db_engine.begin() as conn:
        experiment = conn.scalar(text("INSERT INTO training_experiments (status) VALUES ('SUCCEEDED') "
                                      "RETURNING experiment_id"))
        run_id = conn.scalar(text(
            "INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, is_active, "
            "anchor_date) VALUES (:e, 'xgboost', 'SUCCEEDED', 'ml_candidate', true, true, '2011-12-04') "
            "RETURNING run_id"), {"e": experiment})
        conn.execute(text("INSERT INTO forecasts (run_id, sku, origin_week, target_week, predicted_units) VALUES "
                          "(:r, 'A', '2011-11-28', '2011-12-05', 10), (:r, 'B', '2011-11-28', '2011-12-05', 20)"),
                     {"r": run_id})
    readonly = create_engine(test_db_urls["ro"])
    app.dependency_overrides[ro_engine] = lambda: readonly

    def call(question, *replies, option="local_coder", role="staff", **overrides):
        server = fake_llm(*replies)
        url = server.url.removesuffix("/v1")
        changed = settings.model_copy(update={"local_llm_router_url": url, "local_llm_coder_url": url} | overrides)
        app.dependency_overrides[get_settings] = lambda: changed
        session: TestClient = login(role)
        response = session.post("/api/analysis/query", json={"question": question, "option": option})
        body = response.json()
        with db_engine.connect() as conn:
            log = conn.execute(text("SELECT * FROM query_runs ORDER BY query_id DESC LIMIT 1")).mappings().first()
        return SimpleNamespace(
            status=response.status_code, error=body.get("error"), log=log, llm=server, run_id=run_id,
            **(body.get("analysis") or (body if "query_id" in body else {})))

    yield call
    readonly.dispose()
