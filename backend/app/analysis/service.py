"""질문 1건을 처리한다: 기간 계산 → LLM → SQL 검사 → 기간 비교 → 실행 → 기록."""

import asyncio
import math
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.analysis.question_period import CLARIFY, OUT_OF_RANGE, UNSUPPORTED, QuestionPeriod, resolve_period
from app.api.errors import ApiError
from app.auth import User
from app.llm.adapter import SERVICE, CallPolicy, CallStats, Deadline, LlmError, generate
from app.llm.options import LlmOption
from app.llm.prompt import build_messages, prompt_version, retry_messages
from app.llm.schema import ANSWER_SCHEMA, SchemaViolation, parse_answer
from app.sqlguard.ast_check import CheckedSql, SqlBlocked, check_sql
from app.sqlguard.execute import QueryResult, SqlFailed, run_readonly
from app.sqlguard.period import PeriodRejected, extract_weeks

# 검사기가 먼저 찾아낸 SQL 실수. DB에 보냈다면 받았을 오류 코드를 LLM에 알려주고 고칠 기회를 준다.
MISTAKES = {"SYNTAX_ERROR": "42601", "UNKNOWN_COLUMN": "42703"}

Cell = int | float | str | bool | None
Decider = Literal["server", "llm", "sql_guard"]


class Period(BaseModel):
    """서버가 질문에서 계산해 SQL과 대조한 기간. `weeks`는 주 시작일(월요일)이다."""

    start_week: date
    end_week: date
    weeks: list[date]


class AnalysisResponse(BaseModel):
    query_id: int
    code: str  # OK 또는 분석 오류 코드
    message: str
    decided_by: Decider | None  # 답하지 않은 경우 누가 거절했는지
    failure_type: str | None
    option: str
    model: str
    anchor_date: date
    period: Period | None
    uses_forecast: bool
    forecast_run_id: int | None
    sql: str | None
    sql_description: str | None  # LLM이 결과를 보기 전에 쓴 조회 방법 설명
    columns: list[str]
    rows: list[list[Cell]]
    truncated: bool
    llm_request_count: int  # 수정 재시도 포함, 재호출 제외
    sql_execution_count: int
    queue_wait_ms: int
    llm_ms: int | None
    sql_ms: int | None
    total_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None


class Rejected(Exception):
    def __init__(self, code: str, message: str, failure_type: str | None = None, decided_by: Decider | None = None,
                 retry: bool = False, sqlstate: str | None = None):
        super().__init__(code)
        self.code = code
        self.message = message
        self.failure_type = failure_type
        self.decided_by = decided_by
        self.retry = retry
        self.sqlstate = sqlstate


@dataclass
class Trace:
    """도중에 실패해도 남겨야 하는 기록."""

    stats: CallStats = field(default_factory=CallStats)
    model: str | None = None  # 실제로 답한 모델
    llm_requests: int = 0
    llm_ms: int | None = None
    last_llm_ms: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    sql: str | None = None
    description: str | None = None
    sql_verdict: str | None = None
    sql_executions: int = 0
    sql_ms: int | None = None


async def analyze(question: str, option: LlmOption, user: User, policy: CallPolicy = SERVICE, *, engine: Engine,
                  readonly: Engine, deadline_s: float) -> AnalysisResponse:
    started, deadline = time.monotonic(), Deadline(deadline_s)
    weeks = await asyncio.to_thread(_data_weeks, engine)
    anchor = weeks[-1] + timedelta(days=6)
    period, trace = resolve_period(question, anchor, weeks), Trace()
    result, rejected = None, None
    try:
        if period.code:
            raise Rejected(period.code, _period_message(period.code, weeks), decided_by="server")
        messages = build_messages(question, anchor, weeks, period.sales_weeks, period.needs_forecast,
                                  period.parts)
        result = await _answer(messages, option, period, weeks, policy, deadline, trace, readonly)
    except Rejected as error:
        rejected = error
    code = rejected.code if rejected else "OK"
    query_id = await asyncio.to_thread(_record, engine, question, option, user, anchor, period, trace, result, rejected)
    return AnalysisResponse(
        query_id=query_id, code=code, message=rejected.message if rejected else "",
        decided_by=rejected.decided_by if rejected else None, failure_type=rejected.failure_type if rejected else None,
        option=option.name, model=trace.model or option.model, anchor_date=anchor, period=_period(period),
        uses_forecast=period.needs_forecast, forecast_run_id=result.forecast_run_id if result else None,
        sql=trace.sql, sql_description=trace.description, columns=result.columns if result else [],
        rows=[[_cell(value) for value in row] for row in result.rows] if result else [],
        truncated=result.truncated if result else False, llm_request_count=trace.llm_requests,
        sql_execution_count=trace.sql_executions, queue_wait_ms=trace.stats.queue_wait_ms, llm_ms=trace.llm_ms,
        sql_ms=trace.sql_ms, total_ms=round((time.monotonic() - started) * 1000),
        prompt_tokens=trace.prompt_tokens, completion_tokens=trace.completion_tokens)


async def _answer(messages: list[dict], option: LlmOption, period: QuestionPeriod, weeks: list[date],
                  policy: CallPolicy, deadline: Deadline, trace: Trace, readonly: Engine) -> QueryResult:
    """SQL을 고쳐 달라는 재시도는 한 번만 한다. 고친 SQL도 같은 검사를 거친다."""
    try:
        return await _attempt(messages, option, period, weeks, policy, deadline, trace, readonly)
    except Rejected as error:
        if not error.retry or deadline.remaining() * 1000 < trace.last_llm_ms:
            raise
        messages = retry_messages(messages, trace.sql, error.code, error.sqlstate)
    return await _attempt(messages, option, period, weeks, policy, deadline, trace, readonly)


async def _attempt(messages: list[dict], option: LlmOption, period: QuestionPeriod, weeks: list[date],
                   policy: CallPolicy, deadline: Deadline, trace: Trace, readonly: Engine) -> QueryResult:
    answer = await _ask(messages, option, policy, deadline, trace)
    if answer.status == "clarify":
        raise Rejected(CLARIFY, answer.message or "질문을 조금 더 구체적으로 적어 주세요.", decided_by="llm")
    if answer.status == "unsupported":
        raise Rejected(UNSUPPORTED, answer.message or "가진 데이터로는 답할 수 없는 질문입니다.", decided_by="llm")
    trace.sql, trace.description, trace.sql_verdict = answer.sql, answer.explanation, None
    try:
        checked = check_sql(answer.sql)
    except SqlBlocked as error:
        trace.sql_verdict = error.code
        if error.code in MISTAKES:
            raise Rejected("SQL_FAILED", error.detail, "sql_error", retry=True,
                           sqlstate=MISTAKES[error.code]) from None
        raise Rejected("SQL_BLOCKED", error.detail, "blocked", decided_by="sql_guard") from None
    trace.sql_verdict = "ALLOWED"
    _compare(checked, period, weeks)
    trace.sql_executions += 1
    sql_started = time.monotonic()
    try:
        return await asyncio.to_thread(run_readonly, readonly, checked, round(deadline.remaining() * 1000))
    except SqlFailed as error:
        raise Rejected("SQL_FAILED", "생성된 SQL을 실행하지 못했습니다.", "sql_error", retry=True,
                       sqlstate=error.sqlstate) from None
    finally:
        trace.sql_ms = (trace.sql_ms or 0) + round((time.monotonic() - sql_started) * 1000)


async def _ask(messages: list[dict], option: LlmOption, policy: CallPolicy, deadline: Deadline, trace: Trace):
    stats = trace.stats
    trace.llm_requests += 1
    started, waited_ms = time.monotonic(), stats.queue_wait_ms + stats.resend_wait_ms
    try:
        result = await generate(option, messages, ANSWER_SCHEMA, deadline, policy, stats)
    except LlmError as error:
        raise Rejected(error.code, str(error), "system_failure") from None
    finally:  # 시간 초과로 끝난 추론도 센다. 기다린 시간은 따로 기록돼 있다
        waited_ms = stats.queue_wait_ms + stats.resend_wait_ms - waited_ms
        trace.last_llm_ms = max(0, round((time.monotonic() - started) * 1000) - waited_ms)
        trace.llm_ms = (trace.llm_ms or 0) + trace.last_llm_ms
    trace.model = result.model
    if result.prompt_tokens is not None:
        trace.prompt_tokens = (trace.prompt_tokens or 0) + result.prompt_tokens
    if result.completion_tokens is not None:
        trace.completion_tokens = (trace.completion_tokens or 0) + result.completion_tokens
    try:
        return parse_answer(result.content)
    except SchemaViolation as error:
        raise Rejected("SQL_FAILED", str(error), "schema_error") from None


def _compare(checked: CheckedSql, period: QuestionPeriod, weeks: list[date]) -> None:
    """질문이 요구한 뷰와 주를 SQL이 정확히 읽는지 본다. 위에서부터 처음 맞는 규칙을 쓴다."""
    reads_sales, reads_forecast = "weekly_sales" in checked.views, "forecast_next_week" in checked.views
    if period.sales_weeks is None and (reads_sales or reads_forecast and not period.needs_forecast):
        message = ("예상 판매량과 비교할 판매 기간을 적어 주세요. 예: '이번 주', '최근 4주'" if period.needs_forecast
                   else _period_message(CLARIFY, weeks))
        raise Rejected(CLARIFY, message, decided_by="server")

    def mismatch(detail: str) -> Rejected:
        return Rejected("PERIOD_MISMATCH", detail, "period", decided_by="server", retry=True)

    if reads_forecast and not period.needs_forecast:
        raise mismatch("실제 판매량을 물었는데 SQL이 예측값을 읽습니다.")
    if period.needs_forecast and not reads_forecast:
        raise mismatch("예측을 물었는데 SQL이 예측값을 읽지 않습니다.")
    if period.sales_weeks is None:
        return
    if not reads_sales:
        raise mismatch("기간을 물었는데 SQL이 판매 데이터를 읽지 않습니다.")
    try:
        found = extract_weeks(checked, weeks)
    except PeriodRejected as error:
        raise Rejected(error.code, error.detail, "period", decided_by="server", retry=True) from None
    if found != period.sales_weeks:
        raise mismatch("SQL이 읽는 기간이 질문의 기간과 다릅니다.")


def _data_weeks(engine: Engine) -> list[date]:
    with engine.connect() as conn:
        weeks = list(conn.scalars(text("SELECT DISTINCT week_start FROM weekly_sales ORDER BY week_start")))
    if not weeks:
        raise ApiError(404, "NO_SALES_DATA", "적재한 판매 데이터가 없습니다.")
    return weeks


def _period_message(code: str, weeks: list[date]) -> str:
    if code == OUT_OF_RANGE:
        return f"데이터에 없는 기간입니다. {weeks[0]} 주부터 {weeks[-1]} 주까지 조회할 수 있습니다."
    if code == UNSUPPORTED:
        return "데이터가 주 단위라 월별·일별 값은 구할 수 없습니다. '최근 4주'처럼 주 단위로 적어 주세요."
    return ("어느 기간을 말하는지 알 수 없습니다. '이번 주', '지난주', '최근 4주', "
            f"'{weeks[-1]} 주', '전체 기간', '다음 주 예상 판매량'처럼 적어 주세요.")


def _period(period: QuestionPeriod) -> Period | None:
    weeks = sorted(period.sales_weeks or ())
    return Period(start_week=weeks[0], end_week=weeks[-1], weeks=weeks) if weeks else None


def _cell(value: Any) -> Cell:
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):  # NaN과 무한대는 JSON 숫자로 쓸 수 없다
        return value if math.isfinite(value) else str(value)
    return value if value is None or isinstance(value, int | str) else str(value)


def _record(engine: Engine, question: str, option: LlmOption, user: User, anchor: date, period: QuestionPeriod,
            trace: Trace, result: QueryResult | None, rejected: Rejected | None) -> int:
    weeks = sorted(period.sales_weeks or ())
    values = {
        "role": user.role, "question": _storable(question), "provider": "gemini" if option.is_external else "local",
        "model": trace.model or option.model, "prompt_version": prompt_version(), "anchor_date": anchor,
        "period_start": weeks[0] if weeks else None, "period_end": weeks[-1] if weeks else None,
        "outcome_code": rejected.code if rejected else "OK",
        "failure_type": rejected.failure_type if rejected else None, "sql_verdict": trace.sql_verdict,
        "generated_sql": _storable(trace.sql), "sql_execution_count": trace.sql_executions,
        "row_count": len(result.rows) if result else None,
        "queue_wait_ms": trace.stats.queue_wait_ms, "llm_ms": trace.llm_ms, "sql_ms": trace.sql_ms,
        "llm_resend_count": trace.stats.resend_count, "llm_resend_wait_ms": trace.stats.resend_wait_ms,
        "prompt_tokens": trace.prompt_tokens, "completion_tokens": trace.completion_tokens,
        "forecast_run_id": result.forecast_run_id if result else None,
    }
    names = ", ".join(values)
    with engine.begin() as conn:
        return conn.scalar(text(f"INSERT INTO query_runs ({names}) VALUES (:{names.replace(', ', ', :')}) "
                                "RETURNING query_id"), values)


def _storable(value: str | None) -> str | None:
    return value.replace("\0", "\ufffd") if value else value  # PostgreSQL의 text에는 NUL을 넣을 수 없다
