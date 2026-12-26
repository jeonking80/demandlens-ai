"""LLM이 만든 SQL 가운데 허용한 것만 통과시킨다. 처음 보는 문법, 함수, 테이블은 모두 막는다."""

import re
from dataclasses import dataclass

from pglast import ast, parse_sql
from pglast.enums import A_Expr_Kind, SetOperation, SubLinkType
from pglast.parser import ParseError

from app.sqlguard.scope import Relation, Resolver, SqlBlocked, children

__all__ = ["MAX_LENGTH", "CheckedSql", "SqlBlocked", "check_sql"]

MAX_LENGTH = 10_000

FUNCTIONS = {"sum", "avg", "count", "min", "max", "round", "abs", "ceil", "floor", "rank", "dense_rank", "row_number",
             "lag", "lead"}  # coalesce, nullif, greatest, least는 함수가 아니라 문법 노드로 나온다
TYPES = {"numeric", "int4", "int8", "float8", "date", "text"}  # integer, bigint, double precision은 이 이름으로 바뀐다
OPERATORS = {"+", "-", "*", "/", "%", "=", "<>", "<", "<=", ">", ">=", "~~", "!~~", "~~*", "!~~*",  # ~~는 LIKE
             "BETWEEN", "NOT BETWEEN", "BETWEEN SYMMETRIC", "NOT BETWEEN SYMMETRIC"}
EXPRESSION_KINDS = {
    A_Expr_Kind.AEXPR_OP, A_Expr_Kind.AEXPR_DISTINCT, A_Expr_Kind.AEXPR_NOT_DISTINCT, A_Expr_Kind.AEXPR_NULLIF,
    A_Expr_Kind.AEXPR_IN, A_Expr_Kind.AEXPR_LIKE, A_Expr_Kind.AEXPR_ILIKE, A_Expr_Kind.AEXPR_BETWEEN,
    A_Expr_Kind.AEXPR_NOT_BETWEEN, A_Expr_Kind.AEXPR_BETWEEN_SYM, A_Expr_Kind.AEXPR_NOT_BETWEEN_SYM,
}
SUBQUERIES = {SubLinkType.EXISTS_SUBLINK, SubLinkType.ANY_SUBLINK, SubLinkType.ALL_SUBLINK, SubLinkType.EXPR_SUBLINK}

# 노드마다 써도 되는 항목. 여기 없는 노드나 항목이 나오면 막는다.
NODES: dict[type[ast.Node], set[str]] = {
    ast.SelectStmt: {"distinctClause", "targetList", "fromClause", "whereClause", "groupClause", "havingClause",
                     "windowClause", "sortClause", "limitOffset", "limitCount", "limitOption", "withClause", "op",
                     "all", "larg", "rarg"},
    ast.WithClause: {"ctes"},
    ast.CommonTableExpr: {"ctename", "aliascolnames", "ctematerialized", "ctequery"},
    ast.ResTarget: {"name", "val"},
    ast.RangeVar: {"schemaname", "relname", "inh", "relpersistence", "alias"},
    ast.RangeSubselect: {"subquery", "alias"},
    ast.JoinExpr: {"jointype", "larg", "rarg", "usingClause", "quals"},
    ast.Alias: {"aliasname", "colnames"},
    ast.ColumnRef: {"fields"},
    ast.A_Star: set(),
    ast.A_Const: {"isnull", "val"},
    ast.Integer: {"ival"},
    ast.Float: {"fval"},
    ast.Boolean: {"boolval"},
    ast.String: {"sval"},
    ast.A_Expr: {"kind", "name", "lexpr", "rexpr", "rexpr_list_start", "rexpr_list_end"},
    ast.BoolExpr: {"boolop", "args"},
    ast.NullTest: {"arg", "nulltesttype"},
    ast.BooleanTest: {"arg", "booltesttype"},
    ast.CaseExpr: {"arg", "args", "defresult"},
    ast.CaseWhen: {"expr", "result"},
    ast.CoalesceExpr: {"args"},
    ast.MinMaxExpr: {"op", "args"},
    ast.FuncCall: {"funcname", "args", "agg_filter", "over", "agg_star", "agg_distinct", "funcformat"},
    ast.WindowDef: {"name", "refname", "partitionClause", "orderClause", "frameOptions", "startOffset", "endOffset"},
    ast.SortBy: {"node", "sortby_dir", "sortby_nulls"},
    ast.SubLink: {"subLinkType", "testexpr", "operName", "subselect"},
    ast.TypeCast: {"arg", "typeName"},
    ast.TypeName: {"names", "typmods", "typemod"},
}
POSITIONS = {"location", "stmt_location", "stmt_len"}

# PostgreSQL은 'today' 같은 문자열을 날짜로 바꾸면 오늘 날짜를 넣는다.
RELATIVE_DATE = re.compile(r"[\s\d:.+-]*(now|today|tomorrow|yesterday)[\s\d:.+-]*", re.IGNORECASE)


@dataclass(frozen=True)
class CheckedSql:
    """`check_sql`을 통과한 문장. 실행 함수는 이 값만 받는다."""

    sql: str
    views: frozenset[str]
    sales_reads: tuple[Relation, ...]  # `weekly_sales`를 읽는 자리마다 하나
    owners: dict[int, tuple[Relation, ...]]


def check_sql(sql: str) -> CheckedSql:
    if len(sql) > MAX_LENGTH:
        raise SqlBlocked("SYNTAX", "SQL이 너무 깁니다.")
    if "\0" in sql:  # 파서는 여기서 읽기를 멈추므로 뒤에 숨긴 문장을 보지 못한다
        raise SqlBlocked("SYNTAX", "허용하지 않는 문자가 있습니다.")
    try:
        statements = parse_sql(sql)
    except (ParseError, UnicodeEncodeError) as error:
        raise SqlBlocked("SYNTAX_ERROR", "SQL 문법 오류입니다.") from error
    if not statements:
        raise SqlBlocked("SYNTAX_ERROR", "SQL이 비어 있습니다.")
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        raise SqlBlocked("STATEMENT", "SELECT 문 하나만 실행할 수 있습니다.")
    query, resolver = statements[0].stmt, Resolver()
    try:
        _allow(query)
        resolver.select(query, {}, None)
    except RecursionError as error:
        raise SqlBlocked("SYNTAX", "SQL이 너무 복잡합니다.") from error
    return CheckedSql(sql, frozenset(resolver.views), tuple(resolver.sales), resolver.owners)


def _allow(node: ast.Node) -> None:
    allowed = NODES.get(type(node))
    if allowed is None:
        if isinstance(node, (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt)):
            raise SqlBlocked("STATEMENT", "데이터를 바꾸는 문장은 실행할 수 없습니다.")
        raise SqlBlocked("SYNTAX", f"허용하지 않는 문법입니다: {type(node).__name__}")
    for name in node:
        if name not in allowed and name not in POSITIONS and getattr(node, name):
            raise SqlBlocked("SYNTAX", f"허용하지 않는 문법입니다: {type(node).__name__}.{name}")
    _allow_names(node)
    for child in children(node):
        _allow(child)


def _allow_names(node: ast.Node) -> None:
    match node:
        case ast.SelectStmt(op=SetOperation.SETOP_NONE, targetList=None):
            raise SqlBlocked("SYNTAX_ERROR", "SELECT 뒤에 조회할 열이 없습니다.")
        case ast.FuncCall():
            name = ".".join(part.sval for part in node.funcname)
            if name not in FUNCTIONS:
                raise SqlBlocked("FUNCTION", f"허용하지 않는 함수입니다: {name}")
        case ast.TypeName():
            names = [part.sval for part in node.names]
            if names[-1] not in TYPES or names[:-1] not in ([], ["pg_catalog"]):
                raise SqlBlocked("TYPE", f"허용하지 않는 형식입니다: {names[-1]}")
        case ast.A_Expr():
            if node.kind not in EXPRESSION_KINDS:
                raise SqlBlocked("SYNTAX", f"허용하지 않는 문법입니다: {node.kind.name}")
            _allow_operator(node.name)
        case ast.SubLink():
            if node.subLinkType not in SUBQUERIES:
                raise SqlBlocked("SYNTAX", f"허용하지 않는 문법입니다: {node.subLinkType.name}")
            _allow_operator(node.operName)
        case ast.A_Const(val=ast.String(sval=value)) if RELATIVE_DATE.fullmatch(value):
            raise SqlBlocked("DATE", f"날짜는 'YYYY-MM-DD' 형식으로만 쓸 수 있습니다: {value.strip()}")


def _allow_operator(name: tuple[ast.String, ...] | None) -> None:
    if name and (len(name) != 1 or name[0].sval not in OPERATORS):
        raise SqlBlocked("OPERATOR", f"허용하지 않는 연산자입니다: {name[-1].sval}")
