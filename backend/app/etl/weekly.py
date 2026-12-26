"""거래를 월요일 시작 주 단위로 집계한다."""

from datetime import date

from sqlalchemy import Connection, text

TRAIN_END = date(2011, 8, 8)  # 학습 구간의 마지막 주. 상위 품목은 이 주까지의 판매량으로만 고른다
TOP_PRODUCTS = 50

REBUILD = """
WITH bounds AS (  -- 월요일부터 일요일까지 모두 기록된 주만 쓴다
  SELECT date_trunc('week', min(occurred_at) + interval '6 days' )::date AS first_week,
         date_trunc('week', max(occurred_at)::date - 6)::date AS last_week
  FROM (SELECT occurred_at::date AS occurred_at FROM sales_lines) d
), lines AS (
  SELECT sku, date_trunc('week', occurred_at)::date AS week_start, quantity, unit_price_gbp, transaction_type
  FROM sales_lines
  WHERE transaction_type IN ('SALE', 'RETURN')
), complete AS (
  SELECT l.* FROM lines l, bounds b WHERE l.week_start BETWEEN b.first_week AND b.last_week
), top AS (
  SELECT sku FROM complete
  WHERE transaction_type = 'SALE' AND week_start <= :train_end
  GROUP BY sku ORDER BY sum(quantity) DESC, sku LIMIT :top
), first_sale AS (
  SELECT sku, min(week_start) AS week_start FROM complete JOIN top USING (sku)
  WHERE transaction_type = 'SALE' GROUP BY sku
), calendar AS (  -- 첫 판매 전 주는 "안 팔린 주"가 아니라 "없던 상품"이므로 만들지 않는다
  SELECT f.sku, g.week::date AS week_start
  FROM first_sale f, bounds b, generate_series(f.week_start, b.last_week, interval '7 days') AS g(week)
)
INSERT INTO weekly_sales (sku, week_start, sold_units, gross_sales_gbp, return_units)
SELECT c.sku, c.week_start,
       coalesce(sum(l.quantity) FILTER (WHERE l.transaction_type = 'SALE'), 0),
       coalesce(sum(l.quantity * l.unit_price_gbp) FILTER (WHERE l.transaction_type = 'SALE'), 0),
       coalesce(-sum(l.quantity) FILTER (WHERE l.transaction_type = 'RETURN'), 0)
FROM calendar c LEFT JOIN complete l USING (sku, week_start)
GROUP BY c.sku, c.week_start
"""


def rebuild_weekly(conn: Connection) -> None:
    """`sales_lines`만 보고 다시 집계한다. `store_sales`와 같은 트랜잭션에서 실행한다."""
    conn.execute(text("DELETE FROM weekly_sales"))
    conn.execute(text(REBUILD), {"train_end": TRAIN_END, "top": TOP_PRODUCTS})
    conn.execute(text("UPDATE products p SET active = EXISTS (SELECT 1 FROM weekly_sales w WHERE w.sku = p.sku)"))


def anchor_date(conn: Connection) -> date | None:
    """마지막 완결 주의 일요일. 적재한 데이터가 없으면 None."""
    return conn.scalar(text("SELECT max(week_start) + 6 FROM weekly_sales"))
