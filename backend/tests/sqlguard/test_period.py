import random
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.sqlguard.ast_check import check_sql
from app.sqlguard.period import PeriodRejected, extract_weeks
from tests.ml.test_train import store
from tests.sqlguard.statements import ALLOWED, W

WEEKS = [date(2010, 12, 6) + timedelta(weeks=n) for n in range(52)]
FOUR = "week_start BETWEEN '2011-11-07' AND '2011-11-28'"
UNVERIFIABLE, MISMATCH = "PERIOD_UNVERIFIABLE", "PERIOD_MISMATCH"


def extract(sql):
    try:
        weeks = extract_weeks(check_sql(sql), WEEKS)
    except PeriodRejected as error:
        return error.code
    return weeks if weeks is None else [f"{week:%m-%d}" for week in sorted(weeks)]


def where(condition):
    return extract(f"SELECT sum(sold_units) FROM {W} WHERE {condition}")


NOVEMBER = ["11-07", "11-14", "11-21", "11-28"]


@pytest.mark.parametrize("condition,expected", [
    (FOUR, NOVEMBER),
    ("week_start BETWEEN '2011-11-07' AND '2011-12-04'", NOVEMBER),
    ("week_start >= '2011-11-07'", NOVEMBER),
    ("week_start IN ('2011-11-07', '2011-11-28')", ["11-07", "11-28"]),
    (f"{FOUR} AND week_start <> '2011-11-14'", ["11-07", "11-21", "11-28"]),
    ("week_start = '2011-11-28' OR sku = '22384'", UNVERIFIABLE),
    (f"{FOUR} AND week_start + 7 = '2011-11-28'", UNVERIFIABLE),
    (f"{FOUR} AND NOT (week_start = '2011-11-14')", UNVERIFIABLE),
    ("week_start BETWEEN '2021-01-01' AND '2021-12-31'", MISMATCH),
    # 그 밖의 형태
    ("'2011-11-21' <= week_start", ["11-21", "11-28"]),
    ("DATE '2011-11-21' < week_start AND sku = 'A'", ["11-28"]),
    ("week_start = '2011-11-28'::date OR week_start = '2011-11-21'", ["11-21", "11-28"]),
    ("(week_start > '2011-11-14' AND week_start < '2011-11-28') OR week_start = '2010-12-06'", ["12-06", "11-21"]),
    ("sku = 'A' AND (sold_units > 0 AND (week_start = '2011-11-28'))", ["11-28"]),
    ("sku = 'A'", UNVERIFIABLE),
    ("week_start = '2011-11-29'", MISMATCH),
    ("week_start = '2011-11-28' AND week_start = '2011-11-21'", MISMATCH),
    (f"{FOUR} AND week_start NOT IN ('2011-11-14')", UNVERIFIABLE),
    (f"{FOUR} AND week_start IS NOT NULL", UNVERIFIABLE),
    (f"{FOUR} AND week_start::text <> '2011-11-14'", UNVERIFIABLE),
    (f"{FOUR} AND CASE WHEN week_start = '2011-11-14' THEN false ELSE true END", UNVERIFIABLE),
    (f"{FOUR} AND week_start = (SELECT max(first_sale_week) FROM analytics.product_summary)", UNVERIFIABLE),
    (f"{FOUR} AND coalesce(week_start, '2011-11-14') <> '2011-11-14'", UNVERIFIABLE),
    ("week_start BETWEEN SYMMETRIC '2011-11-28' AND '2011-11-07'", UNVERIFIABLE),
    ("week_start = '20111128'", UNVERIFIABLE),
    ("week_start = '2011-02-30'", UNVERIFIABLE),
    ("week_start = NULL", UNVERIFIABLE),
])
def test_condition_forms(condition, expected):
    assert where(condition) == expected


def test_no_condition_and_no_sales_view():
    assert extract(f"SELECT * FROM {W}") == UNVERIFIABLE
    assert extract("SELECT * FROM analytics.product_summary") is None


@pytest.mark.parametrize("name", ALLOWED)
def test_normal_statements(name):
    sql, count = ALLOWED[name]
    weeks = extract(sql)
    assert weeks is None if count is None else len(weeks) == count


ONE = "week_start = '2011-11-28'"


@pytest.mark.parametrize("sql,expected", [
    (f"SELECT sku FROM {W} WHERE {ONE} UNION SELECT sku FROM {W}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a, {W} b WHERE a.{ONE}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a, {W} b WHERE a.{ONE} AND b.week_start = '2011-11-14'", ["11-14", "11-28"]),
    (f"SELECT 1 FROM {W} a JOIN {W} b ON a.sku = b.sku AND b.week_start = '2011-11-14' WHERE a.{ONE}",
     ["11-14", "11-28"]),
    # OUTER JOIN의 ON은 읽는 행을 줄이지 않거나, 줄여도 WHERE와 다르게 동작한다.
    (f"SELECT 1 FROM {W} a LEFT JOIN {W} b ON a.sku = b.sku AND b.{ONE} WHERE a.{ONE}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a LEFT JOIN {W} b ON a.sku = b.sku AND b.{ONE} WHERE a.{ONE} AND b.{FOUR}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a LEFT JOIN {W} b ON a.sku = b.sku AND a.week_start = b.week_start + 7 "
     f"WHERE a.{ONE} AND b.week_start = '2011-11-21'", ["11-21", "11-28"]),
    # 한 자리의 조건을 다른 자리의 것으로 보지 않는다.
    (f"SELECT 1 FROM {W} a WHERE a.{ONE} AND a.sku IN (SELECT sku FROM {W})", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a WHERE a.sku IN (SELECT b.sku FROM {W} b WHERE a.{ONE})", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a WHERE a.sku IN (SELECT sku FROM {W} WHERE {ONE})", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a WHERE {ONE} AND a.sku IN (SELECT sku FROM {W} WHERE week_start = '2011-11-14')",
     ["11-14", "11-28"]),
    (f"SELECT 1 FROM {W} a WHERE a.{FOUR} AND EXISTS (SELECT 1 FROM {W} b WHERE b.{ONE} AND a.{ONE})", UNVERIFIABLE),
    # 집계한 뒤 주를 빼는 것
    (f"SELECT week_start FROM {W} WHERE {FOUR} GROUP BY week_start HAVING week_start <> '2011-11-14'", UNVERIFIABLE),
    (f"SELECT sku FROM {W} WHERE {FOUR} GROUP BY sku HAVING count(DISTINCT week_start) = 4 AND min(week_start) > "
     "'2011-01-01'", NOVEMBER),
    # 바깥에서만 좁힌 CTE와 이름이 바뀐 열
    (f"WITH c AS (SELECT * FROM {W}) SELECT * FROM c WHERE {ONE}", UNVERIFIABLE),
    (f"SELECT 1 FROM (SELECT week_start AS d FROM {W}) t WHERE d = '2011-11-28'", UNVERIFIABLE),
    (f"SELECT 1 FROM (SELECT first_sale_week AS week_start FROM analytics.product_summary) p, {W} w "
     f"WHERE p.{ONE}", UNVERIFIABLE),
    # 다른 값에 맞춰 좁히는 조인
    (f"WITH m AS (SELECT max(first_sale_week) AS d FROM analytics.product_summary) "
     f"SELECT 1 FROM {W} w JOIN m ON w.week_start = m.d WHERE w.{FOUR}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} w JOIN (SELECT first_sale_week AS week_start FROM analytics.product_summary) p "
     f"USING (week_start) WHERE w.{FOUR}", UNVERIFIABLE),
    (f"SELECT 1 FROM {W} a JOIN {W} b USING (sku, week_start) WHERE a.{ONE} AND b.{ONE}", ["11-28"]),
    (f"SELECT 1 FROM {W} a JOIN {W} b ON a.week_start < b.week_start WHERE a.{FOUR} AND b.{FOUR}", UNVERIFIABLE),
    # ON에서는 아직 나오지 않은 테이블이 보이지 않아 바깥의 w를 가리킨다.
    (f"SELECT 1 FROM {W} w WHERE w.{ONE} AND EXISTS (SELECT 1 FROM analytics.product_summary p "
     f"JOIN analytics.product_summary q ON w.{ONE}, {W} w)", UNVERIFIABLE),
    # 한 자리라도 읽는 주가 없으면 틀린 SQL이다.
    (f"SELECT 1 FROM {W} WHERE {ONE} UNION SELECT 1 FROM {W} WHERE week_start = '2012-01-02'", MISMATCH),
])
def test_every_place_is_checked_separately(sql, expected):
    assert extract(sql) == expected


def random_condition(rng, depth=0):
    def day():
        return f"'{rng.choice(WEEKS) + timedelta(days=rng.choice([0, 0, 0, 3, -400]))}'"

    kind = rng.randrange(6 if depth < 2 else 4)
    if kind == 0:
        return f"week_start {rng.choice(['=', '<>', '<', '<=', '>', '>=', '!='])} {day()}"
    if kind == 1:
        return f"{day()} {rng.choice(['=', '<>', '<', '<=', '>', '>='])} week_start"
    if kind == 2:
        return f"week_start BETWEEN {day()} AND DATE {day()}"
    if kind == 3:
        return f"week_start IN ({', '.join(day() for _ in range(rng.randint(1, 5)))})"
    word = " AND " if kind == 4 else " OR "
    return "(" + word.join(random_condition(rng, depth + 1) for _ in range(rng.randint(2, 3))) + ")"


def test_extracted_weeks_match_what_postgresql_reads(db_engine, clean_db, weekly):
    """무작위 조건 300개의 추출 결과를 실제로 조회한 주와 비교한다."""
    store(db_engine, weekly)
    rng, outcomes = random.Random(8), set()
    with db_engine.connect() as conn:
        for _ in range(300):
            sql = f"SELECT DISTINCT week_start FROM {W} WHERE {random_condition(rng)}"
            actual = frozenset(conn.scalars(text(sql)))
            try:
                assert extract_weeks(check_sql(sql), WEEKS) == actual, sql
                outcomes.add("weeks")
            except PeriodRejected as error:
                assert (error.code, actual) == (MISMATCH, frozenset()), sql
                outcomes.add("empty")
    assert outcomes == {"weeks", "empty"}
