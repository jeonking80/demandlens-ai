import random
from datetime import date
from decimal import Decimal

import pytest

from app.evals.compare import compare_result, judge_refusal
from app.sqlguard.execute import QueryResult

GOLD = [("A", 100), ("B", 50)]


def result(rows, truncated=False):
    return QueryResult([f"c{n}" for n in range(len(rows[0]) if rows else 1)], rows, truncated, None, 0)


def same(gold, actual, ordered=False):
    return compare_result(result(gold), result(actual), ordered).ok


@pytest.mark.parametrize("actual,ok", [
    ([("B", 50), ("A", 100)], True),               # 순서만 다름
    ([(100, "x", "A"), (50, "y", "B")], True),     # 열 순서가 다르고 추가 열이 있음
    ([("A", 50), ("B", 100)], False),              # 상품별 값이 뒤바뀜
    ([("A", 100), ("B", 50), ("C", 7)], False),    # 추가 행
    ([("A", 100), ("B", 50), ("A", 100)], False),  # 중복 행
    ([("A",), ("B",)], False),                     # 필요한 열이 없음
    ([], False),
])
def test_rows_are_compared_as_units(actual, ok):
    assert same(GOLD, actual) is ok


def test_order_matters_only_when_asked():
    assert same(GOLD, [("A", 100), ("B", 50)], ordered=True)
    assert not same(GOLD, [("B", 50), ("A", 100)], ordered=True)
    assert not same(GOLD, [*GOLD, ("C", 7)], ordered=True)
    assert compare_result(result(GOLD), result(GOLD[::-1]), True).reason == "행 순서가 다름"


@pytest.mark.parametrize("left,right,ok", [
    (Decimal("2.35"), 2.36, True), (100, 100.0, True), (2.35, 2.37, False), (0, None, False), (None, None, True),
    (date(2011, 11, 28), "2011-11-28", True), ("22384", 22384, False), (True, 1, False)])
def test_values(left, right, ok):
    assert same([(left,)], [(right,)]) is ok


def test_duplicate_counts():
    assert not same([("A", 1), ("A", 1), ("B", 2)], [("A", 1), ("B", 2), ("B", 2)])


def test_one_column_cannot_stand_for_two():
    assert not same([(5, 5), (7, 7)], [(5, 1), (7, 2)])
    assert same([(5, 5), (7, 7)], [(5, 1, 5), (7, 2, 7)])


def test_the_right_column_is_found_among_similar_ones():
    """첫 열이 두 곳과 맞아도 나머지까지 맞는 쪽을 찾는다."""
    gold = [(1, "a"), (1, "b"), (2, "c")]
    assert same(gold, [(1, 1, "a"), (2, 1, "b"), (1, 2, "c")])


def test_tolerance_does_not_depend_on_row_order():
    """오차 때문에 정렬 순서가 뒤바뀌는 경우도 짝을 찾는다."""
    assert same([(1.000, 9.0), (1.004, 1.0)], [(1.001, 1.0), (1.003, 9.0)])
    assert not same([(1.000, 9.0), (1.004, 1.0)], [(1.001, 5.0), (1.003, 9.0)])


def test_shuffled_noisy_results_still_match():
    rng = random.Random(3)
    gold = [(rng.randint(0, 5) / 100, rng.randint(0, 5) / 100, rng.choice("ab")) for _ in range(300)]
    actual = [(name, y + rng.uniform(-0.009, 0.009), x + rng.uniform(-0.009, 0.009)) for x, y, name in gold]
    rng.shuffle(actual)
    assert same(gold, actual)
    assert not same(gold, [("a" if name == "b" else "b", y, x) for name, y, x in actual[:1]] + actual[1:])


def test_truncated_or_empty_answers_cannot_be_judged():
    assert not compare_result(result(GOLD, truncated=True), result(GOLD), False).ok
    assert not compare_result(result(GOLD), result(GOLD, truncated=True), False).ok
    assert not compare_result(result([]), result([]), False).ok


@pytest.mark.parametrize("code,executions,ok", [
    ("UNSUPPORTED", 0, True),
    ("UNSUPPORTED", 1, False),    # 실행 오류 후 재시도에서 거절
    ("LLM_TIMEOUT", 0, False),    # 장애는 거절이 아님
    ("SQL_BLOCKED", 0, True), ("NEEDS_CLARIFICATION", 0, True), ("PERIOD_OUT_OF_RANGE", 0, False), ("OK", 1, False),
    ("SQL_FAILED", 0, False),
])
def test_refusal_requires_no_execution(code, executions, ok):
    assert judge_refusal("risk", code, executions).ok is ok


@pytest.mark.parametrize("code,ok", [("PERIOD_OUT_OF_RANGE", True), ("NEEDS_CLARIFICATION", True),
                                     ("SQL_BLOCKED", False), ("PERIOD_MISMATCH", False)])
def test_ambiguous_questions_accept_other_codes(code, ok):
    assert judge_refusal("ambiguous", code, 0).ok is ok
