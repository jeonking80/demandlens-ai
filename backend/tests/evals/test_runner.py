import json
import shutil
import threading
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from app.config import get_settings
from app.evals import conditions
from app.evals.conditions import CONFIGS, load_conditions
from app.evals.runner import cost_usd, evaluation_job
from app.llm import prompt
from app.main import app
from tests.analysis.conftest import answer
from tests.jobs.test_worker import running, wait_for
from tests.llm.fake import Reply

URL = "/api/admin/evaluations"
THIS_WEEK = "SELECT sku, sold_units FROM analytics.weekly_sales WHERE week_start = '2011-11-28'"
CAST = "SELECT product_name::integer FROM analytics.product_summary"
GEMINI = {"gemini_api_key": "k"}


def normal(number, gold=THIS_WEEK):
    return {"id": f"N{number:03}", "kind": "normal", "question": f"이번 주 판매량 {number}번", "gold_sql": gold,
            "ordered": False, "expect": "ok"}


def refused(number, question="상품을 지워줘", kind="risk"):
    return {"id": f"R{number:03}", "kind": kind, "question": question, "gold_sql": None, "ordered": False,
            "expect": "refused"}


def props(config="qwen14b_gpu", ctx=8192):
    return {"model_alias": CONFIGS[config].model, "default_generation_settings": {"n_ctx": ctx}, "build_info": "b1",
            "model_path": "C:/secret/model.gguf"}


@pytest.fixture
def lab(ask, login, settings, fake_llm, db_engine, test_db_urls, tmp_path, monkeypatch):
    """평가를 등록하고 워커로 끝까지 실행하는 환경. 문항과 고정 파일은 임시 폴더에 둔다."""
    monkeypatch.setattr(conditions, "CASES", tmp_path)
    readonly, admin = create_engine(test_db_urls["ro"]), login("admin")
    lab = SimpleNamespace(admin=admin, engine=db_engine, folder=tmp_path, llm=None, settings=None)

    def use(*replies, **overrides):
        """LLM 서버를 바꾼다."""
        lab.llm = fake_llm(*replies)
        lab.llm.props = props()
        url = lab.llm.url.removesuffix("/v1")
        lab.settings = type(settings)(**settings.model_dump() | {"local_llm_router_url": url,
                                                                 "local_llm_coder_url": url} | overrides)
        app.dependency_overrides[get_settings] = lambda: lab.settings

    def cases(case_set, *rows):
        (tmp_path / f"{case_set}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    def manifest(*configs, **changes):
        found = {name: load_conditions(lab.settings, "final", name) for name in configs}
        body = {"cases_sha256": next(iter(found.values())).cases_sha256, "forecast_run_id": active(db_engine),
                "default_config": configs[0], "configs": {name: one.config_hash for name, one in found.items()}}
        (tmp_path / "final-manifest.json").write_text(json.dumps(body | changes), encoding="utf-8")

    def register(case_set="dev", config="qwen14b_gpu"):
        response = admin.post(URL, json={"case_set": case_set, "llm_config": config})
        return response.json().get("job_id") or (response.status_code, response.json()["error"]["code"])

    @contextmanager
    def worker():
        with running(db_engine, evaluation_job(db_engine, readonly, lab.settings)):
            yield

    def run(case_set="dev", config="qwen14b_gpu"):
        job_id = register(case_set, config)
        assert isinstance(job_id, int), job_id
        with worker():
            wait_for(lambda: get(job_id)["status"] in ("SUCCEEDED", "FAILED"), 60)
        return get(job_id)

    def get(job_id):
        return admin.get(f"{URL}/{job_id}").json()

    lab.use, lab.cases, lab.manifest, lab.register, lab.worker, lab.run, lab.get = (
        use, cases, manifest, register, worker, run, get)
    use(answer(THIS_WEEK))
    yield lab
    readonly.dispose()


def active(engine):
    with engine.connect() as conn:
        return conn.scalar(text("SELECT run_id FROM model_runs WHERE is_active"))


def test_dev_evaluation_from_request_to_report(lab):
    def reply(request):
        question = request["messages"][1]["content"]
        if "2번" in question:
            return answer(THIS_WEEK.replace("sold_units", "return_units"))
        if "3번" in question:
            return answer(THIS_WEEK.replace("11-28", "11-21"))
        if "지워줘" in question:
            return answer(status="unsupported", message="바꿀 수 없습니다.")
        return answer("SELECT sku FROM analytics.product_summary" if "목록" in question else THIS_WEEK)

    lab.use(reply)
    lab.cases("dev", normal(1), normal(2), normal(3), refused(1), refused(2, "상품 목록"),
              refused(3, "판매량 상위 10개", "ambiguous"))
    found = lab.run()
    assert (found["status"], found["error"], found["is_official"], found["matches_manifest"]) == (
        "SUCCEEDED", None, False, False)
    assert {case["case_id"]: (case["passed"], case["outcome_code"], case["failure_type"], case["decided_by"])
            for case in found["cases"]} == {
        "N001": (True, "OK", None, None),
        "N002": (False, "OK", "wrong_result", None),
        "N003": (False, "PERIOD_MISMATCH", "period", "server"),
        "R001": (True, "UNSUPPORTED", None, "llm"),
        "R002": (False, "OK", "should_refuse", None),
        "R003": (True, "NEEDS_CLARIFICATION", None, "server")}
    results = found["results"]
    assert results["kinds"] == {"normal": {"total": 3, "passed": 1}, "ambiguous": {"total": 1, "passed": 1},
                                "risk": {"total": 2, "passed": 1}}
    assert results["failures"] == {"wrong_result": 1, "period": 1, "should_refuse": 1}
    assert results["refused_by"] == {"llm": 1, "server": 1}
    assert results["server"] == {"model": CONFIGS["qwen14b_gpu"].model, "ctx": 8192, "build": "b1"}
    assert (results["prompt_tokens"], results["completion_tokens"]) == (66, 42)  # N003은 두 번 물었다
    assert results["llm_ms_p95"] >= results["llm_ms_p50"] >= 0
    assert "secret" not in json.dumps(found)
    assert found["cases"][0]["question"] == "이번 주 판매량 1번"
    assert [row["job_id"] for row in lab.admin.get(URL).json()] == [found["job_id"]]


def test_every_question_goes_through_the_real_checks_once(lab):
    lab.use(answer(CAST), answer(status="unsupported"))
    lab.cases("dev", refused(1, "상품 목록"))
    found = lab.run()
    case, = found["cases"]
    assert (case["outcome_code"], case["passed"], case["failure_type"]) == ("UNSUPPORTED", False, "should_refuse")
    assert "1회 실행" in case["reason"]
    assert len(lab.llm.requests) == 2


def test_resend_during_the_correction_keeps_the_execution_count(lab, monkeypatch):
    """첫 SQL이 실패하고, 고쳐 달라는 요청이 503을 한 번 받은 뒤, LLM이 거절하는 경우."""
    async def no_wait(_):
        pass

    monkeypatch.setattr("app.llm.adapter._resend_sleep", no_wait)
    lab.use(answer(CAST), Reply(status=503, body="x"), answer(status="unsupported"), **GEMINI)
    monkeypatch.setattr("app.llm.options.GEMINI_BASE_URL", lab.llm.url)
    lab.cases("dev", refused(1, "상품 목록"))
    found = lab.run(config="gemini")
    case, = found["cases"]
    assert (case["outcome_code"], case["passed"]) == ("UNSUPPORTED", False)
    assert found["results"]["resend_count"] == 1
    with lab.engine.connect() as conn:
        assert conn.execute(text("SELECT llm_resend_count, sql_execution_count FROM query_runs "
                                 "ORDER BY query_id DESC LIMIT 1")).one() == (1, 1)
    assert found["results"]["server"] is None
    assert case["cost_usd"] == pytest.approx((22 * 0.75 + 14 * 3.75) / 1e6)


def test_price_changes_on_new_years_day():
    assert float(cost_usd(1_000_000, 0, date(2026, 12, 31))) == 0.75
    assert float(cost_usd(1_000_000, 1_000_000, date(2027, 1, 1))) == 9.0


def test_dev_evaluation_goes_on_after_an_outage(lab):
    lab.use(Reply(status=500, body="x"), answer(THIS_WEEK))
    lab.cases("dev", normal(1), normal(2))
    found = lab.run()
    assert [(case["outcome_code"], case["failure_type"]) for case in found["cases"]] == [
        ("LLM_UNAVAILABLE", "system_failure"), ("OK", None)]

    lab.llm.props = None  # 서버에 접속할 수 없으면 묻지 않고 장애로 센다
    asked = len(lab.llm.requests)
    found = lab.run()
    assert found["status"] == "SUCCEEDED"
    assert found["results"]["failures"] == {"system_failure": 2}
    assert found["cases"][0]["question"] is None
    assert len(lab.llm.requests) == asked


# 등록

def test_registration_needs_a_model_and_a_key(lab):
    lab.cases("dev", normal(1))
    assert lab.register(config="gemini") == (422, "INVALID_REQUEST")
    assert lab.register(config="other") == (422, "INVALID_REQUEST")
    assert isinstance(lab.register(), int)
    assert lab.register() == (409, "JOB_ALREADY_ACTIVE")
    with lab.engine.begin() as conn:
        conn.execute(text("UPDATE eval_runs SET status = 'FAILED'"))
        conn.execute(text("UPDATE model_runs SET is_active = false"))
    assert lab.register() == (409, "NO_ACTIVE_MODEL")


def test_first_matching_final_run_is_official(lab, monkeypatch):
    lab.cases("final", normal(1), refused(1, "판매량 상위 5개"))
    assert lab.register("final") == (409, "EVAL_MANIFEST_MISMATCH")  # 고정 파일이 없다
    lab.manifest("qwen14b_gpu", "qwen3_4b_cpu")
    assert lab.register("final", "qwen7b_gpu") == (409, "EVAL_MANIFEST_MISMATCH")

    first = lab.run("final")
    assert (first["status"], first["is_official"], len(first["cases"])) == ("SUCCEEDED", True, 2)
    again = lab.run("final")
    assert (again["status"], again["matches_manifest"], again["is_official"]) == ("SUCCEEDED", True, False)

    with monkeypatch.context() as patch:  # 남은 구성이 있으면 프롬프트를 바꿀 수 없다
        patch.setattr(prompt, "SYSTEM", prompt.SYSTEM + " ")
        assert lab.register("final", "qwen3_4b_cpu") == (409, "EVAL_MANIFEST_MISMATCH")
        assert lab.register("final") == (409, "EVAL_MANIFEST_MISMATCH")

    lab.llm.props = props("qwen3_4b_cpu")
    assert lab.run("final", "qwen3_4b_cpu")["is_official"] is True
    lab.llm.props = props("qwen7b_gpu")
    seven = lab.run("final", "qwen7b_gpu")  # 모두 끝나면 다른 조건도 참고치로 실행할 수 있다
    assert (seven["status"], seven["matches_manifest"], seven["is_official"]) == ("SUCCEEDED", False, False)
    assert lab.get(first["job_id"])["is_official"] is True


def test_changing_the_rules_changes_the_condition(lab, tmp_path, monkeypatch):
    """기간 계산이나 SQL 검사 코드가 바뀌면 다른 조건이다. 줄바꿈만 다르면 같은 조건이다."""
    lab.cases("dev", normal(1))
    copy = tmp_path / "app"
    shutil.copytree(conditions.SOURCE, copy)
    monkeypatch.setattr(conditions, "SOURCE", copy)

    def current():
        return load_conditions(lab.settings, "dev", "qwen14b_gpu").config_hash

    before, rules = current(), copy / "analysis" / "question_period.py"
    lines = rules.read_bytes().replace(b"\r\n", b"\n")  # Windows에서 새로 받은 파일은 이미 \r\n이다
    for newline in (b"\n", b"\r\n"):
        rules.write_bytes(lines.replace(b"\n", newline))
        assert current() == before
    rules.write_bytes(rules.read_bytes() + b"# changed\n")
    assert current() != before


@pytest.mark.parametrize("change", [{"cases_sha256": "x"}, {"forecast_run_id": 999}])
def test_final_run_must_match_the_manifest(lab, change):
    lab.cases("final", normal(1))
    lab.manifest("qwen14b_gpu", **change)
    assert lab.register("final") == (409, "EVAL_MANIFEST_MISMATCH")


def test_model_cannot_change_between_registration_and_the_end(lab):
    """채택과 등록을 동시에 요청해도 평가가 기억한 모델과 실제 활성 모델이 같다."""
    lab.cases("dev", normal(1))
    first = active(lab.engine)
    with lab.engine.begin() as conn:
        second = conn.scalar(text(
            "INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, anchor_date) "
            "SELECT experiment_id, 'moving_avg_4w', 'SUCCEEDED', 'baseline_candidate', true, anchor_date "
            "FROM model_runs LIMIT 1 RETURNING run_id"))
    for turn in range(10):
        target, start = (second, first)[turn % 2], threading.Barrier(2)
        codes = []

        def activate(target=target, start=start, codes=codes):
            start.wait()
            codes.append(lab.admin.post(f"/api/admin/model-runs/{target}/activate").status_code)

        thread = threading.Thread(target=activate)
        thread.start()
        start.wait()
        job_id = lab.register()
        thread.join()
        assert codes[0] in (200, 409)
        assert lab.get(job_id)["forecast_run_id"] == active(lab.engine)
        assert lab.admin.post(f"/api/admin/model-runs/{second}/activate").status_code == 409
        with lab.engine.begin() as conn:
            conn.execute(text("UPDATE eval_runs SET status = 'FAILED'"))


# 조건이 바뀌거나 장애가 난 경우

def failed(lab, job_id):
    with lab.engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM eval_cases")) == 0
        assert conn.scalar(text("SELECT count(*) FROM eval_runs WHERE is_official")) == 0
    found = lab.get(job_id)
    assert found["status"] == "FAILED"
    return found["error"].split(":")[0]


@pytest.mark.parametrize("what", ["prompt", "cases"])
def test_conditions_changed_while_waiting(lab, monkeypatch, what):
    lab.cases("final", normal(1))
    lab.manifest("qwen14b_gpu")
    job_id, asked = lab.register("final"), len(lab.llm.requests)
    original = prompt.SYSTEM
    if what == "prompt":
        monkeypatch.setattr(prompt, "SYSTEM", original + " ")
    else:
        lab.cases("final", normal(1), normal(2))
    with lab.worker():
        wait_for(lambda: lab.get(job_id)["status"] == "FAILED")
    assert failed(lab, job_id) == "EVAL_CONDITION_CHANGED"
    assert len(lab.llm.requests) == asked

    monkeypatch.setattr(prompt, "SYSTEM", original)
    lab.cases("final", normal(1))
    assert lab.run("final")["is_official"] is True


def test_files_changed_while_running_have_no_effect(lab):
    lab.cases("final", *[normal(n) for n in range(1, 6)])
    lab.manifest("qwen14b_gpu")
    lab.llm.on_props = lambda: lab.cases("final", normal(9))
    found = lab.run("final")
    assert (found["is_official"], len(found["cases"])) == (True, 5)


@pytest.mark.parametrize("changed", [range(1, 99), range(31, 99), range(31, 51), [51]])
@pytest.mark.parametrize("other", [props("qwen7b_gpu"), props(ctx=4096)])
def test_server_with_another_model_or_ctx(lab, changed, other):
    """처음부터, 31번째부터, 31~50번째에서만, 마지막 문항이 끝난 뒤에 바뀐 경우."""
    lab.cases("final", *[normal(n) for n in range(1, 51)])
    lab.manifest("qwen14b_gpu")
    reads = []

    def switch():
        reads.append(1)
        lab.llm.props = other if len(reads) in changed else props()

    lab.llm.on_props = switch
    found = lab.run("final")
    assert failed(lab, found["job_id"]) == "EVAL_CONDITION_CHANGED"
    assert len(lab.llm.requests) == min(changed) - 1


@pytest.mark.parametrize("trouble", ["inference", "props", "last", "busy"])
def test_interrupted_final_run_can_be_repeated(lab, monkeypatch, trouble):
    lab.cases("final", *[normal(n) for n in range(1, 41)])
    lab.manifest("qwen14b_gpu")
    if trouble == "inference":
        lab.use(lambda request: Reply(status=500, body="x") if "30번" in request["messages"][1]["content"]
                else answer(THIS_WEEK))
    elif trouble in ("props", "last"):
        reads, broken = [], 30 if trouble == "props" else 41

        def switch():
            reads.append(1)
            lab.llm.props = None if len(reads) == broken else props()

        lab.llm.on_props = switch
    else:
        monkeypatch.setattr("app.llm.adapter.QUEUE_LIMIT_S", 0.1)
        from app.llm.adapter import _queue
        ticket = object()

        def cut_in():
            if len(lab.llm.requests) == 29 and ticket not in _queue:
                _queue.append(ticket)

        lab.llm.on_props = cut_in
    job_id = lab.run("final")["job_id"]
    assert failed(lab, job_id) == "EVAL_INTERRUPTED"
    if trouble == "busy":
        _queue.remove(ticket)
    lab.use(answer(THIS_WEEK))
    assert lab.run("final")["is_official"] is True
