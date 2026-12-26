"""SQL이 `weekly_sales`에서 실제로 읽는 주를 구한다."""

import operator
import re
from collections.abc import Callable, Iterator
from datetime import date

from pglast import ast
from pglast.enums import A_Expr_Kind, BoolExprType

from app.sqlguard.ast_check import CheckedSql
from app.sqlguard.scope import WEEK, Relation, children

COMPARE = {"=": operator.eq, "<>": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt,
           ">=": operator.ge}
FLIPPED = {"=": "=", "<>": "<>", "<": ">", "<=": ">=", ">": "<", ">=": "<="}
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

Test = Callable[[date], bool]


class PeriodRejected(Exception):
    """`PERIOD_UNVERIFIABLE`은 읽는 주를 확인할 수 없는 것, `PERIOD_MISMATCH`는 읽는 주가 없는 것이다."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _unverifiable(detail: str) -> PeriodRejected:
    return PeriodRejected("PERIOD_UNVERIFIABLE", detail)


def extract_weeks(checked: CheckedSql, data_weeks: list[date]) -> frozenset[date] | None:
    """판매 뷰를 읽지 않으면 None. 여러 번 읽으면 자리마다 따로 구해 합친다."""
    if not checked.sales_reads:
        return None
    tests = [_week_tests(checked, relation) for relation in checked.sales_reads]
    found = [{week for week in data_weeks if all(test(week) for test in place)} for place in tests]
    if not all(found):
        raise PeriodRejected("PERIOD_MISMATCH", "데이터에 없는 기간을 읽는 부분이 있습니다.")
    return frozenset().union(*found)


def _week_tests(checked: CheckedSql, relation: Relation) -> list[Test]:
    if relation.joined_by_week:
        raise _unverifiable("다른 결과의 week_start에 맞춰 묶으면 읽는 주를 확인할 수 없습니다.")
    tests = []
    for condition in relation.conditions:
        mentioned = [ref for ref in _columns(condition.expr) if _is_week_of(checked, ref, relation)]
        if not mentioned or _links_two_places(checked, condition.expr):
            continue
        if not condition.usable:
            raise _unverifiable("week_start 조건은 WHERE나 INNER JOIN의 ON에 써야 합니다.")
        tests.append(_compile(checked, condition.expr, relation))
    if not tests:
        raise _unverifiable("weekly_sales를 읽는 모든 부분에 week_start 조건이 필요합니다.")
    return tests


def _columns(node: ast.Node) -> Iterator[ast.ColumnRef]:
    if isinstance(node, ast.ColumnRef):
        yield node
    for child in children(node):
        yield from _columns(child)


def _is_week_of(checked: CheckedSql, ref: ast.Node | None, relation: Relation) -> bool:
    return (isinstance(ref, ast.ColumnRef) and ref.fields[-1].sval == WEEK
            and relation in checked.owners.get(id(ref), ()))


def _compile(checked: CheckedSql, expr: ast.Node, relation: Relation) -> Test:
    """`week_start`를 날짜 상수와 비교한 조건과, 그런 조건만 묶은 AND·OR를 함수로 바꾼다."""
    def is_week(node: ast.Node | None) -> bool:
        return _is_week_of(checked, node, relation) and len(checked.owners[id(node)]) == 1

    if isinstance(expr, ast.BoolExpr) and expr.boolop != BoolExprType.NOT_EXPR:
        parts = [_compile(checked, arg, relation) for arg in expr.args]
        combine = all if expr.boolop == BoolExprType.AND_EXPR else any
        return lambda week: combine(part(week) for part in parts)
    if isinstance(expr, ast.A_Expr):
        name = expr.name[0].sval
        if expr.kind == A_Expr_Kind.AEXPR_OP and name in COMPARE:
            if is_week(expr.lexpr):
                value, compare = _date(expr.rexpr), COMPARE[name]
                return lambda week: compare(week, value)
            if is_week(expr.rexpr):
                value, compare = _date(expr.lexpr), COMPARE[FLIPPED[name]]
                return lambda week: compare(week, value)
        if expr.kind == A_Expr_Kind.AEXPR_BETWEEN and is_week(expr.lexpr):
            first, last = map(_date, expr.rexpr)
            return lambda week: first <= week <= last
        if expr.kind == A_Expr_Kind.AEXPR_IN and name == "=" and is_week(expr.lexpr):
            values = set(map(_date, expr.rexpr))
            return lambda week: week in values
    raise _unverifiable("week_start는 날짜와 직접 비교해야 합니다(=, <>, <, <=, >, >=, BETWEEN, IN).")


def _date(node: ast.Node | None) -> date:
    if isinstance(node, ast.TypeCast) and node.typeName.names[-1].sval == "date":
        node = node.arg
    if isinstance(node, ast.A_Const) and isinstance(node.val, ast.String) and ISO_DATE.fullmatch(node.val.sval):
        try:
            return date.fromisoformat(node.val.sval)
        except ValueError:
            pass
    raise _unverifiable("week_start는 'YYYY-MM-DD' 형식의 날짜와 비교해야 합니다.")


def _links_two_places(checked: CheckedSql, expr: ast.Node) -> bool:
    """`a.week_start = b.week_start + 7`처럼 판매 뷰를 읽는 두 자리를 잇는 조건."""
    if not (isinstance(expr, ast.A_Expr) and expr.kind == A_Expr_Kind.AEXPR_OP and expr.name[0].sval == "="):
        return False
    places = set()
    stack = [expr.lexpr, expr.rexpr]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.ColumnRef):
            owners = checked.owners.get(id(node), ())
            if node.fields[-1].sval != WEEK or len(owners) != 1 or not owners[0].is_sales:
                return False
            places.add(owners[0])
        elif isinstance(node, ast.A_Expr) and node.kind == A_Expr_Kind.AEXPR_OP and node.name[0].sval in ("+", "-"):
            stack += [part for part in (node.lexpr, node.rexpr) if part is not None]
        elif not (isinstance(node, ast.A_Const) and isinstance(node.val, ast.Integer)):
            return False
    return len(places) == 2
