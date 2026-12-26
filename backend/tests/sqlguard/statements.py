"""여러 시험이 함께 쓰는 SQL 목록."""

W = "analytics.weekly_sales"

# 개발계획서 Task 8의 필수 차단 목록
BLOCKED = [
    "DELETE FROM analytics.weekly_sales",
    "SELECT 1; DROP TABLE products",
    "WITH x AS (DELETE FROM products RETURNING *) SELECT * FROM x",
    "SELECT * FROM public.sales_lines",
    "SELECT * FROM weekly_sales",
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT pg_sleep(10)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('statement_timeout','0',false)",
    "SELECT * FROM analytics.weekly_sales FOR UPDATE",
    "SELECT * INTO t FROM analytics.weekly_sales",
    "SELECT (SELECT rolname FROM pg_roles LIMIT 1)",
    "SELECT * FROM generate_series(1, 1000000000)",
    "WITH RECURSIVE r AS (SELECT 1 UNION ALL SELECT 1 FROM r) SELECT * FROM r",
    "COPY analytics.weekly_sales TO PROGRAM 'id'",
    "SELECT 'x'::regclass",
]

# 이번 주가 지난주보다 20% 이상 증가한 품목
GROWTH = f"""
WITH cur AS (SELECT sku, product_name, sold_units FROM {W} WHERE week_start = '2011-11-28'),
     prev AS (SELECT sku, sold_units FROM {W} WHERE week_start = '2011-11-21')
SELECT cur.sku, cur.product_name, cur.sold_units, prev.sold_units AS last_week,
       round((cur.sold_units - prev.sold_units) * 100.0 / nullif(prev.sold_units, 0), 1) AS growth_pct
FROM cur JOIN prev ON prev.sku = cur.sku
WHERE cur.sold_units >= prev.sold_units * 1.2
ORDER BY growth_pct DESC NULLS LAST, cur.sku;"""

# (SQL, 읽는 주의 수. 판매 뷰를 읽지 않으면 None)
ALLOWED = {
    "합계": (f"SELECT sum(sold_units) FROM {W} WHERE week_start = DATE '2011-11-28'", 1),
    "순위": (f"""SELECT w.sku, w.product_name, sum(w.sold_units) AS units FROM {W} AS w
               WHERE w.week_start BETWEEN '2011-11-07' AND '2011-11-28'
               GROUP BY w.sku, w.product_name ORDER BY units DESC LIMIT 10""", 4),
    "주간 비교(CTE)": (GROWTH, 2),
    "주간 비교(자기 조인)": (f"""SELECT a.sku, a.sold_units - b.sold_units AS diff FROM {W} a
               JOIN {W} b ON a.sku = b.sku AND a.week_start = b.week_start + 7
               WHERE a.week_start = '2011-11-28' AND b.week_start = '2011-11-21' ORDER BY 2 DESC""", 2),
    "주간 비교(조건부 합계)": (f"""SELECT sku, sum(sold_units) FILTER (WHERE week_start = '2011-11-28') AS this_week,
               sum(CASE WHEN week_start = '2011-11-21' THEN sold_units ELSE 0 END) AS last_week
               FROM {W} WHERE week_start IN ('2011-11-21', '2011-11-28')
               GROUP BY sku HAVING sum(sold_units) > 0""", 2),
    "품목 추이(윈도 함수)": (f"""SELECT week_start, sold_units, lag(sold_units) OVER (ORDER BY week_start) AS previous,
               avg(sold_units) OVER (ORDER BY week_start ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)::numeric(10, 2)
               FROM {W} WHERE sku = 'A' AND week_start >= '2011-10-10' ORDER BY week_start""", 8),
    "평균보다 많은 품목(서브쿼리)": (f"""SELECT product_name, sold_units FROM {W} WHERE week_start = '2011-11-28'
               AND sold_units > (SELECT avg(sold_units) FROM {W} WHERE week_start = '2011-11-28')""", 1),
    "파생 테이블과 순위": (f"""SELECT t.sku, t.units, rank() OVER (ORDER BY t.units DESC) FROM (
               SELECT sku, coalesce(sum(sold_units), 0) AS units FROM {W}
               WHERE week_start >= '2010-12-06' AND week_start <= '2011-11-28' GROUP BY sku) AS t""", 52),
    "UNION": (f"""SELECT '이번 주' AS label, sum(sold_units) FROM {W} WHERE week_start = '2011-11-28' UNION ALL
               SELECT '지난주', sum(sold_units) FROM {W} WHERE week_start = '2011-11-21' ORDER BY label""", 2),
    "예측": ("SELECT product_name, predicted_units, target_week FROM analytics.forecast_next_week "
             "WHERE product_name ILIKE '%a%' ORDER BY predicted_units DESC", None),
    "예측과 판매 비교": (f"""SELECT f.sku, f.predicted_units, w.sold_units FROM analytics.forecast_next_week f
               JOIN {W} w USING (sku) WHERE w.week_start = '2011-11-28'""", 1),
    "상품 정보": ("SELECT sku, first_sale_week FROM analytics.product_summary "
               "WHERE first_sale_week > '2010-12-06' ORDER BY first_sale_week DESC", None),
}
