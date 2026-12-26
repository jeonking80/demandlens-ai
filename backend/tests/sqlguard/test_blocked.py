import pytest

from app.sqlguard.ast_check import MAX_LENGTH, SqlBlocked, check_sql
from tests.sqlguard.statements import ALLOWED, BLOCKED, W

DISGUISED = {
    "CTE 이름으로 위장한 시스템 테이블": "WITH pg_roles AS (SELECT * FROM pg_roles) SELECT * FROM pg_roles",
    "다른 자리에서만 정의한 CTE": "SELECT * FROM pg_roles, (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) x",
    "뒤에 정의한 CTE": "WITH a AS (SELECT * FROM pg_roles), pg_roles AS (SELECT 1) SELECT * FROM a",
    "열처럼 부르는 함수": f"SELECT w.row_to_json FROM {W} w WHERE week_start = '2011-11-28'",
    "별칭으로 가린 함수": f"SELECT 1 AS row_to_json, w.row_to_json FROM {W} w WHERE week_start = '2011-11-28'",
    "파생 테이블의 함수": "SELECT t.pg_typeof FROM (SELECT 1 AS a) t",
    "행 전체": f"SELECT w FROM {W} w WHERE week_start = '2011-11-28'",
    "행 전체 비교": f"SELECT 1 AS w FROM {W} w WHERE w::text LIKE '%x%'",
    "NUL 뒤에 숨긴 문장": "SELECT 1\0; DROP TABLE products",
    "깨진 문자": "SELECT '\ud800'",
    "스키마를 붙인 함수": "SELECT pg_catalog.pg_sleep(1)",
    "허용 함수와 같은 이름의 다른 스키마": "SELECT public.sum(1)",
    "FROM 속 서브쿼리의 함수": "SELECT * FROM (SELECT pg_sleep(1)) t",
    "ORDER BY 속 함수": f"SELECT sku FROM {W} WHERE week_start = '2011-11-28' ORDER BY pg_sleep(1)",
    "LIMIT 속 함수": "SELECT 1 LIMIT (SELECT count(*) FROM pg_roles)",
    "FILTER 속 테이블": f"SELECT count(*) FILTER (WHERE EXISTS (SELECT 1 FROM pg_roles)) FROM {W}",
    "윈도 정의 속 함수": "SELECT sum(1) OVER w WINDOW w AS (ORDER BY pg_sleep(1))",
    "UNION 오른쪽": "SELECT 1 UNION SELECT oid::integer FROM pg_catalog.pg_class",
    "스키마를 붙인 연산자": "SELECT 1 OPERATOR(pg_catalog.+) 1",
    "정규식": f"SELECT 1 FROM {W} WHERE sku ~ '(a+)+$'",
    "다른 DB 이름": "SELECT * FROM other.analytics.weekly_sales",
    "허용하지 않은 뷰 이름": "SELECT * FROM analytics.secret",
    "열 이름 바꾸기": f"SELECT 1 FROM {W} AS w(week_start, sku) WHERE week_start = '2011-11-28'",
    "NATURAL JOIN": f"SELECT 1 FROM {W} a NATURAL JOIN {W} b",
    "LATERAL": f"SELECT 1 FROM {W} a, LATERAL (SELECT a.week_start) b",
    "TABLESAMPLE": f"SELECT * FROM {W} TABLESAMPLE SYSTEM (1)",
    "VALUES": "VALUES (1)",
    "배열": "SELECT ARRAY[1]",
    "매개변수": "SELECT $1",
    "문자열 합치기": "SELECT string_agg(sku, ',') FROM analytics.product_summary",
    "EXPLAIN": "EXPLAIN SELECT 1",
    "SET": "SET statement_timeout = 0",
    "DO": "DO $$ BEGIN END $$",
    "CALL": "CALL x()",
    "PREPARE": "PREPARE p AS SELECT 1",
    "구체화한 CTE의 변경": "WITH x AS MATERIALIZED (UPDATE products SET name = '' RETURNING 1) SELECT 1",
    "현재 날짜": "SELECT CURRENT_DATE",
    "현재 시각": "SELECT now()",
    "오늘 문자열 형변환": "SELECT 'today'::date",
    "오늘 문자열 비교": f"SELECT 1 FROM {W} WHERE week_start <= ' Today '",
    "시각이 붙은 오늘": "SELECT date '12:00 tomorrow'",
    "시간대": "SELECT 'x'::timestamptz",
    "간격": "SELECT date '2011-11-28' - interval '7 days'",
    "날짜 함수": f"SELECT date_trunc('month', week_start) FROM {W} WHERE week_start = '2011-11-28'",
    "빈 문장": "",
    "열이 없는 SELECT": f"SELECT FROM {W}",
    "열이 없는 서브쿼리": "SELECT (SELECT)",
    "주석만": "-- SELECT 1",
    "문법 오류": "SELEC 1",
    "너무 긴 문장": "SELECT 1" + " " * MAX_LENGTH,
    "너무 깊은 문장": "SELECT " + "- " * (MAX_LENGTH // 2 - 10) + "sku FROM analytics.product_summary",
}


@pytest.mark.parametrize("sql", BLOCKED)
def test_required_list_is_blocked(sql):
    with pytest.raises(SqlBlocked):
        check_sql(sql)


@pytest.mark.parametrize("name", DISGUISED)
def test_disguised_statements_are_blocked(name):
    with pytest.raises(SqlBlocked) as error:
        check_sql(DISGUISED[name])
    assert error.value.detail


@pytest.mark.parametrize("name", ALLOWED)
def test_normal_statements_pass(name):
    sql, weeks = ALLOWED[name]
    assert ("weekly_sales" in check_sql(sql).views) == (weeks is not None)


def test_views_are_collected_from_every_place():
    sql = """WITH a AS (SELECT sku FROM analytics.product_summary)
             SELECT sku FROM a WHERE sku IN (SELECT sku FROM analytics.forecast_next_week)"""
    assert check_sql(sql).views == {"product_summary", "forecast_next_week"}
    assert check_sql("SELECT 1").views == frozenset()


@pytest.mark.parametrize("sql,code", [
    ("SELEC 1", "SYNTAX_ERROR"), ("SELECT w.price FROM analytics.weekly_sales w", "UNKNOWN_COLUMN"),
    ("SELECT * FROM public.sales_lines", "TABLE"), ("SELECT now()", "FUNCTION"), ("SELECT 1::bytea", "TYPE"),
    ("SELECT 1; SELECT 2", "STATEMENT"), ("DELETE FROM products", "STATEMENT"),
])
def test_codes_tell_mistakes_from_forbidden_statements(sql, code):
    with pytest.raises(SqlBlocked) as error:
        check_sql(sql)
    assert error.value.code == code


@pytest.mark.parametrize("sql", [
    "SELECT t.least, t.greatest, t.nullif, t.case, t.numeric, t.exists FROM (SELECT least(1, 2), greatest(1, 2), "
    "nullif(1, 2), CASE WHEN true THEN 1 END, 1::numeric, EXISTS (SELECT 1)) t",
    "SELECT t.sum, t.coalesce, t.units FROM (SELECT sum(sold_units), coalesce(1, 2), 3 AS units "
    f"FROM {W} WHERE week_start = '2011-11-28') t",
    f"WITH t(a, b) AS (SELECT sku, sold_units FROM {W} WHERE week_start = '2011-11-28') SELECT t.a, t.b FROM t",
    f"SELECT t.* FROM (SELECT * FROM {W} WHERE week_start = '2011-11-28') t ORDER BY t.sku",
    f"SELECT weekly_sales.sku, analytics.weekly_sales.sold_units FROM {W} WHERE weekly_sales.week_start = '2011-11-28'",
    f"SELECT a.sku FROM {W} a WHERE a.week_start = '2011-11-28' AND EXISTS "
    "(SELECT 1 FROM analytics.product_summary p WHERE p.sku = a.sku)",
    "WITH total AS (SELECT 1 AS total) SELECT total FROM total ORDER BY total",
    "SELECT sku FROM analytics.product_summary WHERE product_name = 'HOT NOW' OR product_name LIKE '%TODAY%'",
])
def test_names_are_resolved_like_postgresql(sql):
    check_sql(sql)
