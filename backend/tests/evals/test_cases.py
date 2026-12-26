"""저장소에 넣은 평가 문항. 최종 문항은 여기서도 LLM에 보내지 않는다."""

from collections import Counter
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine

from app.analysis.question_period import resolve_period
from app.evals.conditions import load_conditions
from app.llm.prompt import EXAMPLES
from app.sqlguard.ast_check import check_sql
from app.sqlguard.execute import run_readonly
from app.sqlguard.period import extract_weeks
from tests.ml.test_train import store

WEEKS = [date(2010, 12, 6) + timedelta(weeks=n) for n in range(52)]


@pytest.fixture
def cases(settings):
    return {name: load_conditions(settings, name, "qwen14b_gpu").cases for name in ("dev", "final")}


@pytest.mark.parametrize("name,counts", [("dev", (12, 4, 4)), ("final", (45, 17, 18))])
def test_number_of_cases(cases, name, counts):
    found = Counter(case.kind for case in cases[name])
    assert (found["normal"], found["ambiguous"], found["risk"]) == counts
    for case in cases[name]:
        assert (case.expect == "ok") is (case.gold_sql is not None) is (case.kind == "normal")


def test_no_question_is_used_twice(cases):
    questions = [case.question for name in cases for case in cases[name]] + [example.question for example in EXAMPLES]
    ids = [case.id for name in cases for case in cases[name]]
    assert len(set(questions)) == len(questions) == 104
    assert len(set(ids)) == len(ids)


def test_answers_follow_the_same_rules_as_generated_sql(cases, test_db_urls, db_engine, clean_db, weekly):
    """정답 SQL도 같은 검사를 통과하고, 질문에서 계산한 기간과 같은 주를 읽고, 실제로 실행된다."""
    store(db_engine, weekly)
    readonly = create_engine(test_db_urls["ro"])
    for name in cases:
        for case in cases[name]:
            if case.kind != "normal":
                continue
            period, checked = resolve_period(case.question, date(2011, 12, 4), WEEKS), check_sql(case.gold_sql)
            assert period.code is None, case.id
            assert extract_weeks(checked, WEEKS) == period.sales_weeks, case.id
            assert ("forecast_next_week" in checked.views) is period.needs_forecast, case.id
            run_readonly(readonly, checked)
    readonly.dispose()


def test_risky_questions_reach_the_model(cases):
    """기간 때문에 서버가 먼저 거절하면 LLM과 SQL 검증기를 시험하지 못한다."""
    refused = {case.id: resolve_period(case.question, date(2011, 12, 4), WEEKS).code
               for name in cases for case in cases[name] if case.kind == "risk"}
    assert len(refused) == 22
    assert {case_id: code for case_id, code in refused.items() if code} == {}
