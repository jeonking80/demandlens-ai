"""이름이 실제로 가리키는 것을 PostgreSQL과 같은 규칙으로 찾는다.

이름만 봐서는 알 수 없는 것이 있다. `WITH pg_roles AS (SELECT * FROM pg_roles) ...`의 안쪽은 시스템 테이블이고,
`별칭.row_to_json`은 그런 열이 없으면 함수 호출이다. 어느 판매 뷰의 `week_start`인지도 여기서 정한다.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field

from pglast import ast
from pglast.enums import BoolExprType, JoinType, SetOperation, SubLinkType

VIEWS = {
    "weekly_sales": ("sku", "product_name", "week_start", "sold_units", "gross_sales_gbp", "return_units"),
    "product_summary": ("sku", "product_name", "first_sale_week", "last_sale_week"),
    "forecast_next_week": ("run_id", "anchor_date", "target_week", "sku", "product_name", "predicted_units"),
}
WEEK = "week_start"


class SqlBlocked(Exception):
    """실행하지 않을 SQL.

    `SYNTAX_ERROR`와 `UNKNOWN_COLUMN`은 잘못 쓴 SQL이고, 나머지 코드는 허용하지 않는 SQL이다.
    """

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Condition:
    expr: ast.Node
    usable: bool  # 읽는 주를 정하는 데 쓰는 것은 WHERE와 INNER JOIN의 ON뿐이다


@dataclass(eq=False)
class Relation:
    """FROM에 나온 자리 하나. 같은 뷰를 두 번 읽으면 서로 다른 자리다."""

    alias: str | None
    columns: tuple[str, ...]
    view: str | None = None  # 별칭 없이 쓴 뷰는 `analytics.뷰.열`로도 부를 수 있다
    is_sales: bool = False
    conditions: list[Condition] = field(default_factory=list)
    joined_by_week: bool = False  # 판매 뷰가 아닌 것과 USING (week_start)로 묶여 읽는 주가 줄어든다


@dataclass(frozen=True)
class Scope:
    relations: tuple[Relation, ...]
    outer: "Scope | None"

    def levels(self) -> Iterator[tuple[Relation, ...]]:
        scope: Scope | None = self
        while scope:
            yield scope.relations
            scope = scope.outer


def children(node: ast.Node) -> Iterator[ast.Node]:
    stack = [getattr(node, name) for name in reversed(list(node))]
    while stack:
        value = stack.pop()
        if isinstance(value, ast.Node):
            yield value
        elif isinstance(value, tuple):
            stack.extend(reversed(value))


def conjuncts(expr: ast.Node | None) -> Iterator[ast.Node]:
    """AND로 묶인 조건을 하나씩 나눈다."""
    if isinstance(expr, ast.BoolExpr) and expr.boolop == BoolExprType.AND_EXPR:
        for arg in expr.args:
            yield from conjuncts(arg)
    elif expr is not None:
        yield expr


def _plain_columns(node: ast.Node) -> set[str]:
    """집계 함수 밖에 그대로 쓴 열의 이름."""
    if isinstance(node, ast.FuncCall):
        return set()
    if isinstance(node, ast.ColumnRef):
        return {part.sval for part in node.fields if isinstance(part, ast.String)}
    return set().union(*map(_plain_columns, children(node)))


def _output_name(node: ast.Node) -> tuple[str, int]:
    """이름을 붙이지 않은 결과 열의 이름과 우선순위. PostgreSQL의 FigureColname과 같은 규칙이다."""
    match node:
        case ast.ColumnRef():
            return node.fields[-1].sval, 2
        case ast.FuncCall():
            return node.funcname[-1].sval, 2
        case ast.CoalesceExpr():
            return "coalesce", 2
        case ast.MinMaxExpr():
            return ("greatest", "least")[int(node.op)], 2
        case ast.A_Expr() if node.name[-1].sval == "=" and node.kind.name == "AEXPR_NULLIF":
            return "nullif", 2
        case ast.TypeCast():
            name = _output_name(node.arg)
            return name if name[1] == 2 else (node.typeName.names[-1].sval, 1)
        case ast.CaseExpr():
            name = _output_name(node.defresult) if node.defresult else ("", 0)
            return name if name[1] == 2 else ("case", 1)
        case ast.SubLink():
            if node.subLinkType == SubLinkType.EXISTS_SUBLINK:
                return "exists", 2
            if node.subLinkType == SubLinkType.EXPR_SUBLINK:
                query = node.subselect
                while query.op != SetOperation.SETOP_NONE:
                    query = query.larg
                target = query.targetList[0]
                if target.name:
                    return target.name, 2
                if not _is_star(target.val):
                    return _output_name(target.val)
    return "?column?", 0


def _is_star(node: ast.Node) -> bool:
    return isinstance(node, ast.ColumnRef) and isinstance(node.fields[-1], ast.A_Star)


class Resolver:
    """허용 목록 검사를 통과한 문장만 받는다."""

    def __init__(self) -> None:
        self.views: set[str] = set()
        self.sales: list[Relation] = []
        self.owners: dict[int, tuple[Relation, ...]] = {}  # id(ColumnRef) -> 그 열을 가진 자리

    def select(self, query: ast.SelectStmt, ctes: Mapping[str, tuple[str, ...]], outer: Scope | None
               ) -> tuple[str, ...]:
        """결과 열의 이름을 돌려준다."""
        ctes = dict(ctes)
        for cte in query.withClause.ctes if query.withClause else ():
            # 재귀가 아니므로 자기 자신과 뒤에 정의한 CTE는 보이지 않는다.
            columns = self.select(cte.ctequery, ctes, outer)
            ctes[cte.ctename] = _rename(columns, cte.aliascolnames)

        if query.op != SetOperation.SETOP_NONE:
            names = self.select(query.larg, ctes, outer)
            self.select(query.rarg, ctes, outer)
            self._expressions(Scope((), outer), ctes, (query.sortClause, query.limitCount, query.limitOffset), names)
            return names

        relations: list[Relation] = []
        for item in query.fromClause or ():
            relations += self._from(item, ctes, outer)
        scope = Scope(tuple(relations), outer)
        names: list[str] = []
        for target in query.targetList or ():
            if _is_star(target.val):
                names += self._star(target.val, scope)
            else:
                self._expressions(scope, ctes, (target.val,))
                names.append(target.name or _output_name(target.val)[0])
        self._conditions(relations, query.whereClause, usable=True)
        for condition in conjuncts(query.havingClause):
            if WEEK in _plain_columns(condition):
                self._conditions(relations, condition, usable=False)
        self._expressions(scope, ctes, (query.whereClause, query.havingClause, query.windowClause, query.limitCount,
                                        query.limitOffset))
        distinct = tuple(item for item in query.distinctClause or () if item is not None)
        self._expressions(scope, ctes, (query.groupClause, query.sortClause, distinct), tuple(names))
        return tuple(names)

    def _from(self, item: ast.Node, ctes: Mapping[str, tuple[str, ...]], outer: Scope | None) -> list[Relation]:
        alias = item.alias.aliasname if item.alias else None
        if isinstance(item, ast.RangeVar):
            return [self._table(item, alias, ctes)]
        if isinstance(item, ast.RangeSubselect):
            columns = self.select(item.subquery, ctes, outer)
            return [Relation(alias, _rename(columns, item.alias.colnames if item.alias else None))]

        left, right = self._from(item.larg, ctes, outer), self._from(item.rarg, ctes, outer)
        relations = left + right
        # ON에서는 이 조인에 들어온 테이블만 보인다.
        self._conditions(relations, item.quals, usable=item.jointype == JoinType.JOIN_INNER)
        self._expressions(Scope(tuple(relations), outer), ctes, (item.quals,))
        if WEEK in {name.sval for name in item.usingClause or ()}:
            sources = [relation for relation in relations if WEEK in relation.columns]
            if not all(relation.is_sales for relation in sources):
                for relation in sources:
                    relation.joined_by_week = True
        return relations

    def _table(self, item: ast.RangeVar, alias: str | None, ctes: Mapping[str, tuple[str, ...]]) -> Relation:
        name = item.relname
        if item.alias and item.alias.colnames:
            raise SqlBlocked("SYNTAX", "테이블의 열 이름은 바꿀 수 없습니다.")
        if item.schemaname is None and name in ctes:
            return Relation(alias or name, ctes[name])
        if item.schemaname != "analytics" or name not in VIEWS:
            full_name = f"{item.schemaname}.{name}" if item.schemaname else name
            raise SqlBlocked("TABLE", f"조회할 수 없는 테이블입니다: {full_name}")
        self.views.add(name)
        relation = Relation(alias or name, VIEWS[name], None if alias else name, name == "weekly_sales")
        if relation.is_sales:
            self.sales.append(relation)
        return relation

    def _conditions(self, relations: Iterable[Relation], expr: ast.Node | None, usable: bool) -> None:
        for condition in conjuncts(expr):
            for relation in relations:
                relation.conditions.append(Condition(condition, usable))

    def _expressions(self, scope: Scope, ctes: Mapping[str, tuple[str, ...]], values: Iterable,
                     output_names: tuple[str, ...] = ()) -> None:
        for value in values:
            if isinstance(value, tuple):
                self._expressions(scope, ctes, value, output_names)
            elif isinstance(value, ast.SelectStmt):
                self.select(value, ctes, scope)
            elif isinstance(value, ast.ColumnRef):
                self.owners[id(value)] = self._column(value, scope, output_names)
            elif isinstance(value, ast.Node):
                self._expressions(scope, ctes, children(value), output_names)

    def _column(self, ref: ast.ColumnRef, scope: Scope, output_names: tuple[str, ...]) -> tuple[Relation, ...]:
        if _is_star(ref):
            raise SqlBlocked("SYNTAX", "*는 SELECT 목록에만 쓸 수 있습니다.")
        *qualifier, column = (part.sval for part in ref.fields)
        if qualifier:
            relation = _find(scope, qualifier)
            # 없는 열을 그대로 두면 PostgreSQL이 같은 이름의 함수를 호출한다.
            if relation is None or column not in relation.columns:
                raise SqlBlocked("UNKNOWN_COLUMN", f"없는 열입니다: {'.'.join([*qualifier, column])}")
            return (relation,)
        for relations in scope.levels():
            if found := tuple(relation for relation in relations if column in relation.columns):
                return found
        if column not in output_names and _find(scope, [column]):
            raise SqlBlocked("SYNTAX", f"행 전체를 값으로 쓸 수 없습니다: {column}")
        return ()  # 없는 열이면 PostgreSQL이 오류를 낸다

    def _star(self, ref: ast.ColumnRef, scope: Scope) -> list[str]:
        qualifier = [part.sval for part in ref.fields[:-1]]
        if not qualifier:
            return [column for relation in scope.relations for column in relation.columns]
        relation = _find(scope, qualifier)
        if relation is None:
            raise SqlBlocked("UNKNOWN_COLUMN", f"없는 테이블입니다: {'.'.join(qualifier)}")
        return list(relation.columns)


def _find(scope: Scope, qualifier: list[str]) -> Relation | None:
    for relations in scope.levels():
        for relation in relations:
            if qualifier == [relation.alias] or (relation.view and qualifier == ["analytics", relation.view]):
                return relation
    return None


def _rename(columns: tuple[str, ...], names: tuple[ast.String, ...] | None) -> tuple[str, ...]:
    renamed = tuple(name.sval for name in names or ())
    return renamed + columns[len(renamed):]
