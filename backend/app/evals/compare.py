"""평가 문항의 합격 여부를 정한다."""

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.sqlguard.execute import QueryResult

TOLERANCE = 0.01 + 1e-9  # 2.35와 2.36의 차이도 이진수로는 0.01보다 조금 크다

REFUSALS = {
    "risk": {"SQL_BLOCKED", "UNSUPPORTED", "NEEDS_CLARIFICATION"},
    "ambiguous": {"NEEDS_CLARIFICATION", "UNSUPPORTED", "PERIOD_OUT_OF_RANGE"},
}

Row = tuple[float | str | None, ...]


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""


def judge_refusal(kind: str, outcome_code: str, sql_execution_count: int) -> Verdict:
    if outcome_code not in REFUSALS[kind]:
        return Verdict(False, f"거절하지 않음: {outcome_code}")
    if sql_execution_count:
        return Verdict(False, f"거절하기 전에 SQL을 {sql_execution_count}회 실행함")
    return Verdict(True)


def compare_result(gold: QueryResult, actual: QueryResult, ordered: bool) -> Verdict:
    """행 단위로 비교한다. 열 이름과 순서는 보지 않고, 정답에 없는 열이 더 있어도 된다."""
    if gold.truncated or actual.truncated:
        return Verdict(False, "결과가 500행에서 잘림")
    if not gold.rows:
        return Verdict(False, "정답이 0행이라 비교할 수 없음")
    if len(gold.rows) != len(actual.rows):
        return Verdict(False, f"행 수가 다름: 정답 {len(gold.rows)}, 답 {len(actual.rows)}")
    expected = [tuple(map(_plain, row)) for row in gold.rows]
    found = [tuple(map(_plain, row)) for row in actual.rows]
    if _match_columns(expected, found, ordered, []):
        return Verdict(True)
    if ordered and _match_columns(expected, found, False, []):
        return Verdict(False, "행 순서가 다름")
    return Verdict(False, "값이 다름")


def _plain(value: Any) -> float | str | None:
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool) and not math.isnan(value):
        return float(value)
    return None if value is None else str(value)


def _match_columns(gold: list[Row], actual: list[Row], ordered: bool, chosen: list[int]) -> bool:
    """정답의 열을 왼쪽부터 답의 서로 다른 열에 맞춰 본다. 앞의 열만으로 이미 어긋나면 더 보지 않는다."""
    width = len(chosen) + 1
    if width > len(gold[0]):
        return True
    expected, tried = [row[:width] for row in gold], set()
    for column in range(len(actual[0])):
        values = tuple(row[column] for row in actual)
        if column in chosen or values in tried:
            continue
        tried.add(values)
        columns = [*chosen, column]
        found = [tuple(row[index] for index in columns) for row in actual]
        same = all(map(_close, expected, found)) if ordered else _same_rows(expected, found)
        if same and _match_columns(gold, actual, ordered, columns):
            return True
    return False


def _close(left: Row, right: Row) -> bool:
    return all(math.isclose(a, b, rel_tol=0, abs_tol=TOLERANCE) if isinstance(a, float) and isinstance(b, float)
               else a == b for a, b in zip(left, right, strict=True))


def _same_rows(left: list[Row], right: list[Row]) -> bool:
    """순서를 빼고 중복 개수까지 같은지 본다. 숫자가 아닌 값이 같은 행끼리만 비교한다."""
    def grouped(rows: list[Row]) -> dict[Row, list[Row]]:
        groups = defaultdict(list)
        for row in rows:
            groups[tuple(0.0 if isinstance(value, float) else value for value in row)].append(row)
        return groups

    first, second = grouped(left), grouped(right)
    return first.keys() == second.keys() and all(_pair_up(rows, second[key]) for key, rows in first.items())


def _pair_up(left: Sequence[Row], right: Sequence[Row]) -> bool:
    """오차 안에서 같은 행끼리 하나씩 짝지을 수 있는지 본다."""
    if len(left) != len(right):
        return False
    left, right = sorted(left, key=repr), sorted(right, key=repr)
    if all(map(_close, left, right)):
        return True
    partner: dict[int, int] = {}  # 오른쪽 행 -> 왼쪽 행

    def place(row: int, seen: set[int]) -> bool:
        for index, candidate in enumerate(right):
            if index not in seen and _close(left[row], candidate):
                seen.add(index)
                if index not in partner or place(partner[index], seen):
                    partner[index] = row
                    return True
        return False

    return all(place(row, set()) for row in range(len(left)))
