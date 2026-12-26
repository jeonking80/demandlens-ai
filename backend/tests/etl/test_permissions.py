import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

FORBIDDEN = [
    "SELECT * FROM public.sales_lines",
    "SELECT * FROM public.query_runs",
    "SELECT * FROM public.weekly_sales",
    "INSERT INTO public.products (sku, name) VALUES ('1', 'x')",
    "CREATE TABLE public.t (x int)",
    "CREATE TABLE analytics.t (x int)",
    "CREATE TEMP TABLE t (x int)",
]


@pytest.fixture(scope="module")
def ro(test_db_urls):
    engine = create_engine(test_db_urls["ro"])
    yield engine
    engine.dispose()


@pytest.mark.parametrize("sql", FORBIDDEN)
def test_forbidden_even_when_read_only_is_turned_off(ro, sql):
    # 읽기 전용 설정은 접속한 쪽이 끌 수 있으므로 권한만으로도 막혀야 한다.
    with ro.connect() as conn:
        conn.execute(text("SET TRANSACTION READ WRITE"))
        with pytest.raises(ProgrammingError) as error:
            conn.execute(text(sql))
    assert error.value.orig.sqlstate == "42501"  # 권한 없음


def test_views_grant_nothing_but_select(ro):
    sql = """SELECT table_schema || '.' || table_name, string_agg(privilege_type, ',')
             FROM information_schema.table_privileges
             WHERE grantee IN ('demandlens_ro', 'PUBLIC') AND table_schema NOT IN ('pg_catalog', 'information_schema')
             GROUP BY 1 ORDER BY 1"""
    with ro.connect() as conn:
        assert [tuple(row) for row in conn.execute(text(sql))] == [
            ("analytics.forecast_next_week", "SELECT"),
            ("analytics.product_summary", "SELECT"),
            ("analytics.weekly_sales", "SELECT"),
        ]


def test_defaults_of_the_read_only_account(ro):
    with ro.connect() as conn:
        assert conn.scalar(text("SHOW default_transaction_read_only")) == "on"
        assert conn.scalar(text("SHOW statement_timeout")) == "5s"


def test_views_are_readable_and_hide_total_sales(ro):
    expected = {
        "weekly_sales": ["sku", "product_name", "week_start", "sold_units", "gross_sales_gbp", "return_units"],
        "product_summary": ["sku", "product_name", "first_sale_week", "last_sale_week"],
        "forecast_next_week": ["run_id", "anchor_date", "target_week", "sku", "product_name", "predicted_units"],
    }
    with ro.connect() as conn:
        for view, columns in expected.items():
            assert list(conn.execute(text(f"SELECT * FROM analytics.{view}")).keys()) == columns
