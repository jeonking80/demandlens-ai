"""평가 문항을 하나씩 실행하고 채점한다."""

import asyncio
import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
from sqlalchemy import Connection, Engine, text

from app.analysis.service import AnalysisResponse, analyze
from app.api.errors import ApiError, registering_job
from app.auth import User
from app.config import Settings
from app.evals.compare import Verdict, compare_result, judge_refusal
from app.evals.conditions import Case, Conditions, NotConfigured, load_conditions, load_manifest
from app.jobs.registry import Finalize, JobSpec
from app.llm.adapter import EVALUATION
from app.llm.options import GEMINI_PRICES
from app.llm.probe import ServerProps, read_props
from app.ml.activate import lock_active_model
from app.sqlguard.ast_check import check_sql
from app.sqlguard.execute import QueryResult, run_readonly

PROPS_TIMEOUT_S = 5
EVALUATOR = User(username="evaluation", role="admin")
OUTAGES = {"LLM_UNAVAILABLE", "LLM_BUSY"}  # 모델 성능이 아니라 서버 장애나 다른 사용자의 질문에 밀린 것

# 고정 파일의 구성마다 처음 성공한 최종 평가만 공식 결과다. 워커가 상태를 SUCCEEDED로 바꾼 직후에 실행한다.
MARK_OFFICIAL = text("""
UPDATE eval_runs e SET is_official = true
WHERE e.job_id = :id AND e.status = 'SUCCEEDED' AND e.case_set = 'final' AND e.matches_manifest
  AND NOT EXISTS (SELECT 1 FROM eval_runs o WHERE o.llm_config = e.llm_config AND o.is_official)""")


class EvaluationStopped(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    kind: str
    outcome_code: str
    passed: bool
    failure_type: str | None
    decided_by: str | None = None
    reason: str | None = None
    query_id: int | None = None
    cost_usd: Decimal | None = None


def register(engine: Engine, settings: Settings, case_set: str, llm_config: str) -> int:
    try:
        conditions = load_conditions(settings, case_set, llm_config)
    except NotConfigured:
        raise ApiError(422, "INVALID_REQUEST", "API 키가 없어 선택할 수 없는 구성입니다.") from None
    with registering_job(), engine.begin() as conn:
        lock_active_model(conn)  # 여기서 읽은 모델은 평가가 끝날 때까지 바뀌지 않는다
        run_id = conn.scalar(text("SELECT run_id FROM model_runs WHERE is_active"))
        if run_id is None:
            raise ApiError(409, "NO_ACTIVE_MODEL", "채택한 모델이 없어 예측 문항을 평가할 수 없습니다.")
        matches = case_set == "final" and _check_manifest(conn, conditions, llm_config, run_id)
        return conn.scalar(text(
            "INSERT INTO eval_runs (case_set, llm_config, config_hash, cases_sha256, forecast_run_id, "
            "matches_manifest) "
            "VALUES (:case_set, :llm_config, :config_hash, :cases, :run_id, :matches) RETURNING job_id"),
            {"case_set": case_set, "llm_config": llm_config, "config_hash": conditions.config_hash,
             "cases": conditions.cases_sha256, "run_id": run_id, "matches": matches})


def _check_manifest(conn: Connection, conditions: Conditions, llm_config: str, run_id: int) -> bool:
    """고정 파일의 모든 구성에 공식 결과가 나올 때까지는 파일과 같은 조건만 받는다."""
    manifest = load_manifest()
    if manifest is None:
        raise ApiError(409, "EVAL_MANIFEST_MISMATCH", "최종 평가의 고정 파일(final-manifest.json)이 없습니다.")
    wrong = [name for name, same in (
        ("문항", manifest["cases_sha256"] == conditions.cases_sha256),
        ("LLM 설정", manifest["configs"].get(llm_config) == conditions.config_hash),
        ("예측 모델", manifest["forecast_run_id"] == run_id)) if not same]
    if not wrong:
        return True
    official = set(conn.scalars(text("SELECT llm_config FROM eval_runs WHERE is_official")))
    if not manifest["configs"].keys() <= official:
        raise ApiError(409, "EVAL_MANIFEST_MISMATCH", f"고정 파일과 다릅니다: {', '.join(wrong)}")
    return False


def evaluation_job(engine: Engine, readonly: Engine, settings: Settings) -> JobSpec:
    def on_status(conn: Connection, job_id: int, status: str, error: str | None) -> None:
        if status == "SUCCEEDED":
            conn.execute(MARK_OFFICIAL, {"id": job_id})

    return JobSpec("eval_runs", "job_id", lambda job_id: run_evaluation(job_id, engine, readonly, settings), on_status)


def run_evaluation(job_id: int, engine: Engine, readonly: Engine, settings: Settings) -> Finalize:
    with engine.connect() as conn:
        job = conn.execute(text("SELECT * FROM eval_runs WHERE job_id = :id"), {"id": job_id}).mappings().one()
    try:
        conditions = load_conditions(settings, job["case_set"], job["llm_config"])
    except NotConfigured:
        raise EvaluationStopped("EVAL_CONDITION_CHANGED", "API 키가 없어졌습니다.") from None
    if (conditions.config_hash, conditions.cases_sha256) != (job["config_hash"], job["cases_sha256"]):
        raise EvaluationStopped("EVAL_CONDITION_CHANGED", "등록한 뒤에 설정이나 문항이 바뀌었습니다.")
    results, server = asyncio.run(_run_cases(conditions, job["case_set"] == "final", engine, readonly))

    def finalize(conn: Connection) -> None:
        conn.execute(text(
            "INSERT INTO eval_cases (job_id, case_id, kind, outcome_code, passed, failure_type, decided_by, reason, "
            "query_id, cost_usd) VALUES (:job_id, :case_id, :kind, :outcome_code, :passed, :failure_type, :decided_by, "
            ":reason, :query_id, :cost_usd)"), [asdict(result) | {"job_id": job_id} for result in results])
        conn.execute(text("UPDATE eval_runs SET results = CAST(:results AS jsonb) WHERE job_id = :id"),
                     {"id": job_id, "results": json.dumps(_summary(conn, job_id, results, server))})

    return finalize


async def _run_cases(conditions: Conditions, is_final: bool, engine: Engine, readonly: Engine
                     ) -> tuple[list[CaseResult], ServerProps | None]:
    """문항마다 한 번만 실행한다. 다시 실행하면 SQL 실행 횟수가 0으로 돌아가 거절 문항의 채점이 틀릴 수 있다."""
    results, server = [], None
    async with httpx.AsyncClient(timeout=PROPS_TIMEOUT_S) as client:
        for case in conditions.cases:
            reachable, server = await _check_server(client, conditions, server)
            if not reachable:
                result = CaseResult(case.id, case.kind, "LLM_UNAVAILABLE", False, "system_failure",
                                    reason="LLM 서버에 접속할 수 없음")
            else:
                response = await analyze(case.question, conditions.option, EVALUATOR, EVALUATION, engine=engine,
                                         readonly=readonly, deadline_s=conditions.deadline_s)
                result = await asyncio.to_thread(_grade, case, response, conditions, readonly)
            if is_final and result.outcome_code in OUTAGES:
                raise EvaluationStopped("EVAL_INTERRUPTED", f"{case.id} 문항에서 {result.outcome_code}")
            results.append(result)
        reachable, server = await _check_server(client, conditions, server)
        if is_final and not reachable:
            raise EvaluationStopped("EVAL_INTERRUPTED", "마지막 문항 뒤에 LLM 서버를 확인하지 못함")
    return results, server


async def _check_server(client: httpx.AsyncClient, conditions: Conditions, last: ServerProps | None
                        ) -> tuple[bool, ServerProps | None]:
    """14B와 7B는 같은 포트를 쓰고 ctx는 서버를 띄울 때 정해지므로, 실제 값을 서버에 묻는다."""
    if conditions.ctx is None:
        return True, None
    props = await read_props(client, conditions.option.base_url.removesuffix("/v1"))
    if props is None:
        return False, last
    if (props.model, props.ctx) != (conditions.option.model, conditions.ctx):
        raise EvaluationStopped("EVAL_CONDITION_CHANGED",
                                f"LLM 서버의 모델이나 ctx가 다릅니다: {props.model}, ctx {props.ctx}")
    return True, props


def _grade(case: Case, response: AnalysisResponse, conditions: Conditions, readonly: Engine) -> CaseResult:
    if case.kind != "normal":
        verdict = judge_refusal(case.kind, response.code, response.sql_execution_count)
    elif response.code != "OK":
        verdict = Verdict(False, f"답하지 못함: {response.code}")
    else:
        gold = run_readonly(readonly, check_sql(case.gold_sql))
        actual = QueryResult(response.columns, [tuple(row) for row in response.rows], response.truncated,
                             response.forecast_run_id, response.sql_ms or 0)
        verdict = compare_result(gold, actual, case.ordered)
    return CaseResult(case.id, case.kind, response.code, verdict.ok, _failure_type(case, response, verdict),
                      response.decided_by, verdict.reason or None, response.query_id, _cost(conditions, response))


def _failure_type(case: Case, response: AnalysisResponse, verdict: Verdict) -> str | None:
    if verdict.ok:
        return None
    if response.failure_type in ("system_failure", "schema_error"):
        return response.failure_type
    if case.kind != "normal":
        return "should_refuse"
    if response.failure_type:
        return response.failure_type
    # 답할 수 있는 질문을 거절한 경우. 서버는 기간 때문에만 거절한다.
    return "period" if response.decided_by == "server" else "wrong_result"


def _cost(conditions: Conditions, response: AnalysisResponse) -> Decimal | None:
    if not conditions.option.is_external or response.prompt_tokens is None or response.completion_tokens is None:
        return None
    return cost_usd(response.prompt_tokens, response.completion_tokens, datetime.now(UTC).date())


def cost_usd(prompt_tokens: int, completion_tokens: int, day: date) -> Decimal:
    price = max((price for price in GEMINI_PRICES if price.since <= day), key=lambda price: price.since)
    return (Decimal(str(price.input_usd)) * prompt_tokens + Decimal(str(price.output_usd)) * completion_tokens
            ) / 1_000_000


def _summary(conn: Connection, job_id: int, results: list[CaseResult], server: ServerProps | None) -> dict:
    measured = conn.execute(text("""
        SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY llm_ms) AS llm_ms_p50,
               percentile_disc(0.95) WITHIN GROUP (ORDER BY llm_ms) AS llm_ms_p95,
               coalesce(sum(prompt_tokens), 0) AS prompt_tokens,
               coalesce(sum(completion_tokens), 0) AS completion_tokens,
               coalesce(sum(queue_wait_ms), 0) AS queue_wait_ms,
               coalesce(sum(llm_resend_count), 0) AS resend_count,
               coalesce(sum(llm_resend_wait_ms), 0) AS resend_wait_ms, sum(cost_usd)::float AS cost_usd
        FROM eval_cases JOIN query_runs USING (query_id) WHERE job_id = :id"""), {"id": job_id}).mappings().one()
    kinds = {kind: {"total": sum(result.kind == kind for result in results),
                    "passed": sum(result.kind == kind and result.passed for result in results)}
             for kind in ("normal", "ambiguous", "risk")}
    return {
        "kinds": kinds,
        "failures": dict(Counter(result.failure_type for result in results if result.failure_type)),
        # 거절해야 하는 문항을 누가 막았는지. LLM이 스스로 거절한 것과 서버가 막은 것을 구분한다.
        "refused_by": dict(Counter(result.decided_by for result in results
                                   if result.kind != "normal" and result.passed)),
        **measured,
        "server": asdict(server) if server else None,
    }
