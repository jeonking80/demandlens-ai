import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

NEW_RUN = """
INSERT INTO model_runs (experiment_id, algorithm, status, selection_role, is_eligible, is_active, anchor_date)
VALUES (:e, :a, 'SUCCEEDED', :role, :active, :active, '2011-12-04') RETURNING run_id
"""


@pytest.mark.parametrize("table,columns,values", [
    ("import_runs", "file_name", "'a.xlsx'"),
    ("training_experiments", "error", "NULL"),
    ("eval_runs", "case_set, llm_config, config_hash, cases_sha256", "'dev', 'gemini', 'h', 'c'"),
])
def test_only_one_job_can_wait_or_run(conn, table, columns, values):
    conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"))
    with pytest.raises(IntegrityError):
        conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"))


def test_forecast_view_shows_only_the_next_week_of_the_active_model(conn):
    conn.execute(text("INSERT INTO products (sku, name) VALUES ('22384', 'BAG')"))
    sql = "INSERT INTO training_experiments (status) VALUES ('SUCCEEDED') RETURNING experiment_id"
    experiment = conn.scalar(text(sql))
    for algorithm, role, active, units in (("xgboost", "ml_candidate", True, 10), ("lightgbm", None, False, 99)):
        run = conn.scalar(text(NEW_RUN), {"e": experiment, "a": algorithm, "role": role, "active": active})
        conn.execute(text("INSERT INTO forecasts VALUES (:r, '22384', '2011-11-21', '2011-11-28', 1), "
                          "(:r, '22384', '2011-11-28', '2011-12-05', :u)"), {"r": run, "u": units})
    found = conn.execute(text("SELECT anchor_date::text, target_week::text, product_name, predicted_units "
                              "FROM analytics.forecast_next_week")).all()
    assert [tuple(row) for row in found] == [("2011-12-04", "2011-12-05", "BAG", 10)]


def test_product_summary_covers_only_analyzed_products(conn):
    conn.execute(text("INSERT INTO products (sku, name) VALUES ('1', 'A'), ('2', 'B')"))
    conn.execute(text("INSERT INTO weekly_sales VALUES ('1', '2011-01-03', 5, 5, 0), ('1', '2011-01-10', 0, 0, 0)"))
    sql = "SELECT sku, first_sale_week::text, last_sale_week::text FROM analytics.product_summary"
    found = conn.execute(text(sql)).all()
    assert [tuple(row) for row in found] == [("1", "2011-01-03", "2011-01-03")]
