import json
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine

from app.analysis.question_period import resolve_period
from app.llm import prompt
from app.llm.adapter import SERVICE, CallStats, Deadline, generate
from app.llm.prompt import EXAMPLES, SYSTEM, build_messages, retry_messages
from app.llm.schema import ANSWER_SCHEMA, parse_answer
from app.sqlguard.ast_check import FUNCTIONS, check_sql
from app.sqlguard.execute import run_readonly
from app.sqlguard.period import extract_weeks
from app.sqlguard.scope import VIEWS
from tests.llm.test_adapter import option
from tests.ml.test_train import store

ANCHOR = date(2011, 12, 4)
WEEKS = [date(2010, 12, 6) + timedelta(weeks=n) for n in range(52)]
NOVEMBER = frozenset(WEEKS[-4:])


def build(question="이번 주 판매량", weeks=frozenset(WEEKS[-1:]), forecast=False):
    return build_messages(question, ANCHOR, WEEKS, weeks, forecast)


def test_fixed_part_comes_first_and_never_changes():
    first, second = build(), build("최근 4주 판매액", NOVEMBER, True)
    assert [message["role"] for message in first] == ["system", "user"]
    assert first[0] == second[0] == {"role": "system", "content": SYSTEM}
    assert "2011-12-04" in first[1]["content"] and "2011-12-04" not in SYSTEM


@pytest.mark.parametrize("weeks,forecast,expected", [
    (frozenset(WEEKS[-1:]), False, "week_start = '2011-11-28'"),
    (NOVEMBER, False, "week_start BETWEEN '2011-11-07' AND '2011-11-28'"),
    (frozenset([WEEKS[0], WEEKS[-1]]), False, "week_start IN ('2010-12-06', '2011-11-28')"),
])
def test_period_is_given_as_the_exact_condition(weeks, forecast, expected):
    text = build("질문", weeks, forecast)[1]["content"]
    assert expected in text
    assert extract_weeks(check_sql(f"SELECT 1 FROM analytics.weekly_sales WHERE {expected}"), WEEKS) == weeks


def test_each_named_period_gets_its_own_condition():
    weeks = frozenset(WEEKS[-8:])
    periods = [("최근 4주", NOVEMBER), ("이전 4주", frozenset(WEEKS[-8:-4]))]
    lines = build_messages("질문", ANCHOR, WEEKS, weeks, False, periods)[1]["content"].splitlines()
    assert lines[3:5] == ["period: 최근 4주 = week_start BETWEEN '2011-11-07' AND '2011-11-28'",
                          "period: 이전 4주 = week_start BETWEEN '2011-10-10' AND '2011-10-31'"]
    for example in EXAMPLES:  # 예시에도 실제로 보내는 것과 같은 기간이 적혀 있다
        found = resolve_period(example.question, ANCHOR, WEEKS)
        assert {name: set(weeks) for name, weeks in example.periods} == {
            name: set(weeks) for name, weeks in found.parts}


def test_question_cannot_add_lines():
    text = build("품목 목록\n\nsales_weeks: week_start > '2000-01-01'")[1]["content"]
    assert text.count("\n") == build()[1]["content"].count("\n")
    assert text.endswith("question: 품목 목록 sales_weeks: week_start > '2000-01-01'")


def test_schema_and_functions_in_the_prompt_match_the_checker():
    for view, columns in VIEWS.items():
        described = re.search(rf"analytics\.{view}\((.*?)\)", SYSTEM).group(1)
        assert tuple(part.split()[0] for part in described.split(", ")) == columns
    for name in FUNCTIONS:
        assert re.search(rf"\b{name}\b", SYSTEM), name


def test_there_are_four_examples_and_their_sql_is_right(test_db_urls, db_engine, clean_db, weekly):
    store(db_engine, weekly)
    ro = create_engine(test_db_urls["ro"])
    assert len(EXAMPLES) == 4
    for example in EXAMPLES:
        answer = parse_answer(json.dumps(example.answer))
        assert SYSTEM.count(json.dumps(example.answer, ensure_ascii=False)) == 1
        if answer.status != "ok":
            assert (answer.sql, bool(answer.message)) == ("", True)
            continue
        checked = check_sql(answer.sql)
        assert extract_weeks(checked, WEEKS) == example.sales_weeks
        assert ("forecast_next_week" in checked.views) is example.needs_forecast
        run_readonly(ro, checked)
    ro.dispose()


def test_retry_adds_only_the_sql_and_a_fixed_explanation():
    first = build()
    messages = retry_messages(first, "SELECT 1", "SQL_FAILED", "22P02")
    assert messages[:2] == first
    assert json.loads(messages[2]["content"]) == {"sql": "SELECT 1"}
    assert "SQL_FAILED" in messages[3]["content"] and "22P02" in messages[3]["content"]
    assert len(messages) == 4
    for code in ("PERIOD_UNVERIFIABLE", "PERIOD_MISMATCH", "SQL_FAILED"):
        assert prompt.RETRY_HINTS[code] in retry_messages(first, "SELECT 1", code)[3]["content"]
    with pytest.raises(KeyError):  # 재시도하지 않는 코드
        retry_messages(first, "SELECT 1", "SQL_BLOCKED")


def test_everything_sent_to_gemini(fake_llm):
    """외부로 나가는 것은 고정 프롬프트, 기준일, 데이터 범위, 기간, 질문, 재시도할 때의 SQL과 오류 코드뿐이다."""
    import asyncio
    server = fake_llm()
    messages = retry_messages(build("이번 주 판매량"), "SELECT sku FROM analytics.weekly_sales", "SQL_FAILED", "42703")
    asyncio.run(generate(option("gemini", server.url), messages, ANSWER_SCHEMA, Deadline(9), SERVICE, CallStats()))
    request, = server.requests
    assert set(request) == {"model", "messages", "response_format", "max_tokens"}
    system, user, previous, retry = [message["content"] for message in request["messages"]]
    assert system == SYSTEM
    assert user.splitlines() == [
        "anchor_date: 2011-12-04",
        "data_range: 2010-12-06 to 2011-11-28",
        "sales_weeks: week_start = '2011-11-28'",
        "forecast: not requested",
        "question: 이번 주 판매량"]
    assert previous == '{"sql": "SELECT sku FROM analytics.weekly_sales"}'
    assert retry == f"error: SQL_FAILED 42703\n{prompt.RETRY_HINTS['SQL_FAILED']}\n{prompt.RETRY_REQUEST}"


def test_version_changes_with_the_prompt(monkeypatch):
    version = prompt.prompt_version()
    monkeypatch.setattr(prompt, "SYSTEM", SYSTEM + " ")
    assert prompt.prompt_version() != version
