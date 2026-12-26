import json
import threading
import time

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from app.analysis import service
from app.config import get_settings
from app.llm.adapter import _queue
from app.main import app
from tests.analysis.conftest import answer
from tests.jobs.test_worker import wait_for
from tests.llm.fake import Reply

SALES = "analytics.weekly_sales"
FORECAST = "analytics.forecast_next_week"
THIS_WEEK = f"SELECT sku, sold_units FROM {SALES} WHERE week_start = '2011-11-28' ORDER BY sku"
LAST_WEEK = THIS_WEEK.replace("11-28", "11-21")
FOUR_WEEKS = f"SELECT sum(sold_units) AS units FROM {SALES} WHERE week_start BETWEEN '2011-11-07' AND '2011-11-28'"
IN_2021 = f"SELECT sum(sold_units) FROM {SALES} WHERE week_start = '2021-01-04'"
NO_WEEK = f"SELECT sku, sum(sold_units) FROM {SALES} GROUP BY sku"
NEXT_WEEK = f"SELECT sku, predicted_units FROM {FORECAST} ORDER BY predicted_units DESC"
PRODUCTS = "SELECT sku, product_name FROM analytics.product_summary ORDER BY sku"


def test_answer_and_log(ask, weekly):
    found = ask("이번 주 판매량", answer(THIS_WEEK, explanation="이번 주를 조회합니다."))
    this_week = weekly[weekly.week_start.astype(str) == "2011-11-28"].sort_values("sku")
    assert (found.status, found.code, found.message) == (200, "OK", "")
    assert found.columns == ["sku", "sold_units"]
    assert found.rows == this_week[["sku", "sold_units"]].values.tolist()
    assert (found.sql, found.sql_description, found.truncated) == (THIS_WEEK, "이번 주를 조회합니다.", False)
    assert found.period == {"start_week": "2011-11-28", "end_week": "2011-11-28", "weeks": ["2011-11-28"]}
    assert (found.llm_request_count, found.sql_execution_count, found.forecast_run_id) == (1, 1, None)
    log = found.log
    assert log["query_id"] == found.query_id
    assert log["model"] == found.model == "fake-model"  # 실제로 답한 모델
    assert (log["role"], log["question"]) == ("staff", "이번 주 판매량")
    assert (log["provider"], log["outcome_code"]) == ("local", "OK")
    assert (log["sql_verdict"], log["generated_sql"], log["row_count"]) == ("ALLOWED", THIS_WEEK, 3)
    assert (str(log["period_start"]), str(log["period_end"])) == ("2011-11-28", "2011-11-28")
    assert (log["prompt_tokens"], log["completion_tokens"], log["failure_type"]) == (11, 7, None)
    assert None not in (log["llm_ms"], log["sql_ms"], log["queue_wait_ms"])


def test_forecast_keeps_the_model_that_made_it(ask):
    found = ask("다음 주 예상 판매량", answer(NEXT_WEEK))
    assert (found.code, found.rows) == ("OK", [["B", 20.0], ["A", 10.0]])
    assert found.forecast_run_id == found.log["forecast_run_id"] == found.run_id


@pytest.mark.parametrize("question,code", [
    ("판매량 상위 10개 상품", "NEEDS_CLARIFICATION"), ("월별 판매량", "UNSUPPORTED"),
    ("오늘 판매량", "PERIOD_OUT_OF_RANGE")])
def test_refused_before_calling_the_llm(ask, question, code):
    found = ask(question, answer(PRODUCTS))
    assert (found.status, found.error["code"], found.decided_by) == (422, code, "server")
    assert found.error["message"] == found.message != ""
    assert found.log["model"] == "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M"
    assert (found.llm.requests, found.llm_request_count, found.sql_execution_count) == ([], 0, 0)
    assert (found.log["outcome_code"], found.log["llm_ms"], found.log["generated_sql"]) == (code, None, None)


def test_questions_without_sales_figures_are_not_stopped(ask):
    found = ask("첫 판매 주가 가장 늦은 상품", answer(PRODUCTS))
    assert (found.code, found.period, len(found.rows)) == ("OK", None, 3)


@pytest.mark.parametrize("sql", [NO_WEEK, FOUR_WEEKS, IN_2021, NEXT_WEEK])
def test_vague_question_cannot_reach_sales_or_forecasts(ask, sql):
    found = ask("인기 상품 10개", answer(sql))
    assert (found.code, found.decided_by) == ("NEEDS_CLARIFICATION", "server")
    assert (len(found.llm.requests), found.sql_execution_count) == (1, 0)


def test_forecast_compared_with_an_unnamed_period_is_asked_back(ask):
    """고치게 하면 LLM이 비교를 빼고 예측값만 보여줄 수 있다."""
    sql = (f"SELECT f.sku FROM {FORECAST} f WHERE f.predicted_units > "
           f"(SELECT avg(sold_units) FROM {SALES} WHERE week_start = '2011-11-28')")
    found = ask("다음 주 예상 판매량이 평균 판매량보다 많은 품목", answer(sql), answer(NEXT_WEEK))
    assert (found.code, len(found.llm.requests), found.sql_execution_count) == ("NEEDS_CLARIFICATION", 1, 0)
    assert "비교할 판매 기간" in found.message


@pytest.mark.parametrize("question,sql,code", [
    ("이번 주 판매량", LAST_WEEK, "PERIOD_MISMATCH"),  # LLM이 말한 기간도 지난주로 함께 틀린다
    ("이번 주 판매량", NEXT_WEEK, "PERIOD_MISMATCH"),
    ("이번 주 판매량", f"SELECT s.sku, f.predicted_units FROM {SALES} s JOIN {FORECAST} f ON f.sku = s.sku "
                  "WHERE s.week_start = '2011-11-28'", "PERIOD_MISMATCH"),
    ("이번 주 판매량", PRODUCTS, "PERIOD_MISMATCH"),
    ("최근 4주 판매량", f"SELECT sum(sold_units) FROM {SALES} WHERE week_start IN ('2011-11-07', '2011-11-28')",
     "PERIOD_MISMATCH"),
    ("최근 4주 판매량", IN_2021, "PERIOD_MISMATCH"),
    ("최근 4주 판매량", NO_WEEK, "PERIOD_UNVERIFIABLE"),
    ("다음 주 예상 판매량", PRODUCTS, "PERIOD_MISMATCH"),
    ("다음 주 예상 판매량이 이번 주보다 많은 품목", NEXT_WEEK, "PERIOD_MISMATCH"),
])
def test_wrong_period_is_never_run(ask, question, sql, code):
    found = ask(question, answer(sql, period_start="2011-11-21", period_end="2011-11-21"))
    assert (found.status, found.code, found.failure_type) == (422, code, "period")
    assert (len(found.llm.requests), found.sql_execution_count) == (2, 0)  # 한 번만 고칠 기회를 준다
    assert (found.rows, found.sql) == ([], sql)


def test_corrected_sql_is_used(ask):
    found = ask("최근 4주 판매량", answer(IN_2021), answer(FOUR_WEEKS))
    assert (found.code, found.llm_request_count, found.sql_execution_count) == ("OK", 2, 1)
    assert (found.log["prompt_tokens"], found.log["completion_tokens"]) == (22, 14)
    retry = found.llm.requests[1]["messages"]
    assert json.loads(retry[2]["content"]) == {"sql": IN_2021}
    assert retry[3]["content"].startswith("error: PERIOD_MISMATCH\n")


def test_corrected_sql_is_checked_again(ask):
    found = ask("최근 4주 판매량", answer(IN_2021), answer("SELECT * FROM public.sales_lines"))
    assert (found.code, found.sql_execution_count, found.decided_by) == ("SQL_BLOCKED", 0, "sql_guard")


@pytest.mark.parametrize("sql", [
    "DELETE FROM analytics.weekly_sales", "SELECT * FROM public.sales_lines", "SELECT pg_sleep(10)",
    "SELECT 1; SELECT 2"])
def test_forbidden_sql_gets_no_second_chance(ask, sql):
    found = ask("상품 목록", answer(sql))
    assert (found.status, found.code, found.failure_type) == (422, "SQL_BLOCKED", "blocked")
    assert (len(found.llm.requests), found.sql_execution_count) == (1, 0)
    assert found.log["sql_verdict"] not in (None, "ALLOWED")
    assert found.log["generated_sql"] == sql


@pytest.mark.parametrize("sql,sqlstate", [
    ("SELECT p.nme FROM analytics.product_summary p", "42703"), ("SELECT FROM WHERE", "42601"), ("", "42601")])
def test_mistakes_found_before_running_can_be_corrected(ask, sql, sqlstate):
    found = ask("상품 목록", answer(sql), answer(PRODUCTS))
    assert (found.code, found.sql_execution_count) == ("OK", 1)
    assert found.llm.requests[1]["messages"][3]["content"].startswith(f"error: SQL_FAILED {sqlstate}\n")


def test_a_failed_run_is_counted_and_corrected(ask):
    found = ask("상품 목록", answer("SELECT nme FROM analytics.product_summary"), answer(PRODUCTS))
    assert (found.code, found.sql_execution_count) == ("OK", 2)


def test_database_errors_do_not_leak_data(ask):
    broken = "SELECT product_name::integer FROM analytics.product_summary"
    found = ask("상품 목록", answer(broken))
    assert (found.code, found.failure_type, found.sql_execution_count) == ("SQL_FAILED", "sql_error", 2)
    assert "22P02" in found.llm.requests[1]["messages"][3]["content"]
    assert "NAME A" not in json.dumps(found.llm.requests, ensure_ascii=False) + found.message


@pytest.mark.parametrize("status,code", [("clarify", "NEEDS_CLARIFICATION"), ("unsupported", "UNSUPPORTED")])
def test_llm_refusal_never_runs_sql(ask, status, code):
    found = ask("상품 재고", answer(PRODUCTS, status=status, message="재고 데이터가 없습니다."))
    assert (found.code, found.message, found.decided_by) == (code, "재고 데이터가 없습니다.", "llm")
    assert (len(found.llm.requests), found.sql_execution_count, found.sql) == (1, 0, None)


def test_refusal_after_a_failed_run_keeps_the_count(ask):
    found = ask("상품 목록", answer("SELECT product_name::integer FROM analytics.product_summary"),
                answer(status="unsupported"))
    assert (found.code, found.sql_execution_count, found.log["sql_execution_count"]) == ("UNSUPPORTED", 1, 1)
    assert found.message


@pytest.mark.parametrize("reply,status,code,failure", [
    (Reply(status=500, body="x"), 503, "LLM_UNAVAILABLE", "system_failure"),
    (Reply(content="SELECT 1"), 422, "SQL_FAILED", "schema_error")])
def test_llm_failures(ask, reply, status, code, failure):
    found = ask("이번 주 판매량", reply)
    assert (found.status, found.code, found.failure_type) == (status, code, failure)
    assert (len(found.llm.requests), found.sql_execution_count) == (1, 0)
    assert (found.log["outcome_code"], found.log["failure_type"]) == (code, failure)


def test_slow_llm_ends_near_the_deadline(ask):
    started = time.monotonic()
    found = ask("이번 주 판매량", answer(LAST_WEEK, delay_s=0.6), Reply(hang=True), analysis_deadline_s=1.5)
    assert (found.status, found.code, found.llm_request_count) == (504, "LLM_TIMEOUT", 2)
    assert time.monotonic() - started < 1.5 + 2
    assert 1_300 <= found.log["llm_ms"] <= 2_000  # 시간 초과로 끝난 추론도 센다


def test_no_retry_without_enough_time(ask):
    found = ask("이번 주 판매량", answer(LAST_WEEK, delay_s=0.8), answer(THIS_WEEK), analysis_deadline_s=1.2)
    assert (found.code, len(found.llm.requests)) == ("PERIOD_MISMATCH", 1)


def test_sql_time_is_cut_by_the_deadline(ask, monkeypatch):
    given = []
    run = service.run_readonly
    monkeypatch.setattr(service, "run_readonly",
                        lambda engine, checked, ms: given.append(ms) or run(engine, checked, ms))
    ask("이번 주 판매량", answer(THIS_WEEK), analysis_deadline_s=3)
    assert 0 < given[0] <= 3_000


def test_values_that_json_cannot_hold(ask):
    found = ask("상품 목록", answer("SELECT 'NaN'::numeric AS a, 1.50::numeric AS b, NULL AS c, "
                                "date '2011-10-03' AS d, true AS e FROM analytics.product_summary LIMIT 1"))
    assert found.rows == [["nan", 1.5, None, "2011-10-03", True]]


def test_nul_in_the_question_or_sql_is_still_logged(ask):
    found = ask("상품\0 목록", answer("SELECT 1\0; DROP TABLE x"))
    assert (found.code, found.log["question"]) == ("SQL_BLOCKED", "상품\ufffd 목록")


def test_gemini_is_used_only_when_chosen(ask, fake_llm, monkeypatch):
    gemini = fake_llm(answer(THIS_WEEK))
    monkeypatch.setattr("app.llm.options.GEMINI_BASE_URL", gemini.url)
    key = type(get_settings().gemini_api_key)("k")
    assert ask("이번 주 판매량", Reply(status=500, body="x"), gemini_api_key=key).code == "LLM_UNAVAILABLE"
    assert gemini.requests == []
    found = ask("이번 주 판매량", option="gemini", gemini_api_key=key)
    assert (found.code, found.log["provider"], found.llm.requests) == ("OK", "gemini", [])


@pytest.mark.parametrize("body", [
    {"question": "이번 주 판매량", "option": "gemini"}, {"question": "이번 주 판매량", "option": "x"},
    {"question": "  ", "option": "local_coder"}, {"question": "가" * 501, "option": "local_coder"}])
def test_invalid_requests(ask, login, body):
    response = login("staff").post("/api/analysis/query", json=body)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "INVALID_REQUEST")


def test_without_sales_data(ask, db_engine):
    with db_engine.begin() as conn:
        conn.execute(text("DELETE FROM weekly_sales"))
    assert ask("이번 주 판매량", answer(THIS_WEEK)).error["code"] == "NO_SALES_DATA"


def test_leaving_the_page_stops_the_inference(ask, login, fake_llm, settings, db_engine):
    """TestClient로는 접속을 끊을 수 없어 실제 서버를 띄운다."""
    ask("월별 판매량")  # 데이터와 연결을 준비한다
    llm = fake_llm(Reply(hang=True))
    changed = settings.model_copy(update={"local_llm_coder_url": llm.url.removesuffix("/v1")})
    app.dependency_overrides[get_settings] = lambda: changed
    server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        with pytest.raises(httpx.ReadTimeout):
            httpx.post(f"http://127.0.0.1:{port}/api/analysis/query", timeout=1, cookies=dict(login("staff").cookies),
                       json={"question": "이번 주 판매량", "option": "local_coder"})
        assert llm.disconnected.wait(3)
        assert len(llm.requests) == 1
        wait_for(lambda: not _queue, 2)
    finally:
        server.should_exit = True
        thread.join()


def test_llm_options(ask, client, login, settings):
    ask("월별 판매량")
    closed = "http://127.0.0.1:9"
    down = settings.model_copy(update={"local_llm_router_url": closed, "local_llm_coder_url": closed})
    app.dependency_overrides[get_settings] = lambda: down
    found = login("staff").get("/api/llm/options").json()
    assert [(one["name"], one["status"]) for one in found] == [("local_router", "down"), ("local_coder", "down")]
    key = type(settings.gemini_api_key)("gemini-secret-123")
    app.dependency_overrides[get_settings] = lambda: down.model_copy(update={"gemini_api_key": key})
    response = login("staff").get("/api/llm/options")
    assert response.json()[2] == {"name": "gemini", "model": "gemini-3.8-flash", "is_external": True,
                                  "status": "configured", "timeout_s": 60}
    assert "secret" not in response.text and "127.0.0.1" not in response.text


def test_the_model_is_told_the_weeks_of_each_named_period(ask):
    found = ask("지난주보다 판매량이 늘어난 품목", answer(status="clarify"))
    lines = found.llm.requests[0]["messages"][1]["content"].splitlines()
    assert "period: 지난주 = week_start = '2011-11-21'" in lines
    assert "period: 이번 주 = week_start = '2011-11-28'" in lines
