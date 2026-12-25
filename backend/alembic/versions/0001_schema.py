"""기본 테이블, 분석용 뷰, 읽기 전용 권한"""

from alembic import op

revision = "0001"
down_revision = None

TABLES = """
CREATE TYPE job_status AS ENUM ('QUEUED','RUNNING','SUCCEEDED','FAILED');

CREATE TABLE products (
  sku    text PRIMARY KEY,
  name   text NOT NULL,
  active boolean NOT NULL DEFAULT false        -- 분석 대상 50개 품목이면 true
);

CREATE TABLE import_runs (
  job_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  status        job_status NOT NULL DEFAULT 'QUEUED',
  file_name     text NOT NULL,
  dataset_hash  text,
  source_rows   integer, accepted_rows integer, rejected_rows integer,
  rejected_by_reason jsonb,
  error         text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz, finished_at timestamptz
);
CREATE UNIQUE INDEX one_active_import ON import_runs ((true)) WHERE status IN ('QUEUED','RUNNING');

CREATE TABLE sales_lines (
  source_row_key   text PRIMARY KEY,           -- '<파일 SHA-256>:<행번호>'
  import_job_id    bigint NOT NULL REFERENCES import_runs(job_id),
  invoice_no       text NOT NULL,
  sku              text NOT NULL,
  occurred_at      timestamp NOT NULL,
  quantity         integer NOT NULL,           -- 취소는 원본처럼 음수
  unit_price_gbp   numeric(12,4) NOT NULL,
  country          text NOT NULL,
  transaction_type text NOT NULL CHECK (transaction_type IN ('SALE','REVERSED_SALE','RETURN','REVERSED_RETURN'))
);

CREATE TABLE weekly_sales (
  sku             text NOT NULL REFERENCES products(sku),
  week_start      date NOT NULL CHECK (extract(isodow FROM week_start) = 1),
  sold_units      integer NOT NULL CHECK (sold_units >= 0),
  gross_sales_gbp numeric(14,2) NOT NULL,
  return_units    integer NOT NULL DEFAULT 0,
  PRIMARY KEY (sku, week_start)
);

CREATE TABLE training_experiments (            -- 학습 작업의 단위
  experiment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  status        job_status NOT NULL DEFAULT 'QUEUED',
  error         text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz, finished_at timestamptz
);
CREATE UNIQUE INDEX one_active_experiment ON training_experiments ((true)) WHERE status IN ('QUEUED','RUNNING');

CREATE TABLE model_runs (
  run_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  experiment_id bigint NOT NULL REFERENCES training_experiments(experiment_id),
  algorithm     text NOT NULL CHECK (algorithm IN ('naive_last_week','moving_avg_4w','lightgbm','xgboost')),
  status        job_status NOT NULL DEFAULT 'QUEUED',
  train_cutoff  date, val_cutoff date, test_cutoff date, anchor_date date,
  hyperparams   jsonb, feature_list jsonb, lib_versions jsonb, metrics jsonb,
  data_hash     text, model_path text, error text,
  selection_role text CHECK (selection_role IN ('ml_candidate','baseline_candidate')),  -- 검증 구간만으로 확정
  is_eligible   boolean NOT NULL DEFAULT false,
  is_active     boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz, finished_at timestamptz,
  UNIQUE (experiment_id, algorithm),
  UNIQUE (experiment_id, selection_role),
  CHECK (NOT is_eligible OR selection_role IS NOT NULL),
  CHECK (NOT is_active OR (status = 'SUCCEEDED' AND is_eligible))
);
CREATE UNIQUE INDEX one_active_model ON model_runs (is_active) WHERE is_active;

CREATE TABLE forecasts (
  run_id bigint NOT NULL REFERENCES model_runs(run_id),
  sku text NOT NULL REFERENCES products(sku),
  origin_week date NOT NULL, target_week date NOT NULL,
  predicted_units numeric(12,2) NOT NULL CHECK (predicted_units >= 0),
  PRIMARY KEY (run_id, sku, target_week),
  CHECK (target_week = origin_week + 7)
);

CREATE TABLE inventory_scenarios (             -- 전부 가상 데이터
  scenario_id     text NOT NULL,
  sku             text NOT NULL REFERENCES products(sku),
  snapshot_date   date NOT NULL,
  available_units integer NOT NULL CHECK (available_units >= 0),
  inbound_units   integer NOT NULL CHECK (inbound_units >= 0),
  safety_stock    integer NOT NULL CHECK (safety_stock >= 0),
  PRIMARY KEY (scenario_id, sku)
);

CREATE TABLE replenishment_reviews (
  review_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sku             text NOT NULL REFERENCES products(sku),
  forecast_run_id bigint NOT NULL REFERENCES model_runs(run_id),
  anchor_date     date NOT NULL,
  predicted_units numeric(12,2) NOT NULL CHECK (predicted_units >= 0),
  available_units integer NOT NULL CHECK (available_units >= 0),
  inbound_units   integer NOT NULL CHECK (inbound_units >= 0),
  safety_stock    integer NOT NULL CHECK (safety_stock >= 0),
  suggested_order_units integer NOT NULL CHECK (suggested_order_units >= 0),
  created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE query_runs (
  query_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  created_at      timestamptz NOT NULL DEFAULT now(),
  role            text NOT NULL,
  question        text NOT NULL,
  provider        text NOT NULL, model text NOT NULL, prompt_version text NOT NULL,
  anchor_date     date NOT NULL,
  period_start    date, period_end date,
  outcome_code    text NOT NULL,               -- 'OK' 또는 3.3절의 분석 오류 코드
  failure_type    text,
  sql_verdict     text,                        -- SQL 안전성 판정
  generated_sql   text,
  sql_execution_count integer NOT NULL DEFAULT 0,
  row_count       integer,
  queue_wait_ms   integer, llm_ms integer, sql_ms integer,
  llm_resend_count integer NOT NULL DEFAULT 0,
  llm_resend_wait_ms integer NOT NULL DEFAULT 0,
  prompt_tokens   integer, completion_tokens integer,
  forecast_run_id bigint REFERENCES model_runs(run_id)   -- 예측 뷰를 읽은 경우에만
);

CREATE TABLE eval_runs (
  job_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  status        job_status NOT NULL DEFAULT 'QUEUED',
  case_set      text NOT NULL CHECK (case_set IN ('dev','final')),
  llm_config    text NOT NULL CHECK (llm_config IN ('qwen3_4b_cpu','qwen14b_gpu','qwen7b_gpu','gemini')),
  config_hash   text NOT NULL,                 -- 프롬프트·모델·ctx·temperature·스키마
  cases_sha256  text NOT NULL,
  forecast_run_id bigint REFERENCES model_runs(run_id),   -- 등록 시점의 활성 모델
  matches_manifest boolean NOT NULL DEFAULT false,        -- 등록할 때 고정 파일과 일치했는지
  is_official   boolean NOT NULL DEFAULT false,
  results       jsonb, error text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz, finished_at timestamptz,
  CHECK (case_set = 'dev' OR forecast_run_id IS NOT NULL),
  CHECK (NOT is_official OR (status = 'SUCCEEDED' AND case_set = 'final' AND matches_manifest))
);
CREATE UNIQUE INDEX one_active_eval ON eval_runs ((true)) WHERE status IN ('QUEUED','RUNNING');
CREATE UNIQUE INDEX one_official_eval ON eval_runs (llm_config) WHERE is_official;

CREATE TABLE eval_cases (                      -- 평가 1건의 문항별 결과. 문항 원본은 저장소의 jsonl 파일
  job_id        bigint NOT NULL REFERENCES eval_runs(job_id),
  case_id       text NOT NULL,
  kind          text NOT NULL,
  outcome_code  text NOT NULL,
  passed        boolean NOT NULL,
  failure_type  text,
  query_id      bigint REFERENCES query_runs(query_id),   -- 응답시간과 토큰 수는 이 기록에 있다
  cost_usd      numeric(12,6),
  PRIMARY KEY (job_id, case_id)
);
"""

VIEWS = """
CREATE SCHEMA analytics;

CREATE VIEW analytics.weekly_sales AS
SELECT w.sku, p.name AS product_name, w.week_start, w.sold_units, w.gross_sales_gbp, w.return_units
FROM weekly_sales w JOIN products p USING (sku);

-- 판매량 합계를 넣지 않는다. 넣으면 기간 없는 질문이 기간 검증을 거치지 않고 답을 얻는다.
CREATE VIEW analytics.product_summary AS
SELECT w.sku, p.name AS product_name, min(w.week_start) AS first_sale_week, max(w.week_start) AS last_sale_week
FROM weekly_sales w JOIN products p USING (sku)
WHERE w.sold_units > 0
GROUP BY w.sku, p.name;

CREATE VIEW analytics.forecast_next_week AS
SELECT m.run_id, m.anchor_date, f.target_week, f.sku, p.name AS product_name, f.predicted_units
FROM model_runs m JOIN forecasts f USING (run_id) JOIN products p USING (sku)
WHERE m.is_active AND f.target_week = m.anchor_date + 1;
"""

# demandlens_ro 계정은 infra/db/init-roles.sh가 만든다.
PERMISSIONS = """
DO $$ BEGIN
  EXECUTE 'REVOKE ALL ON DATABASE ' || quote_ident(current_database()) || ' FROM PUBLIC';
  EXECUTE 'GRANT CONNECT ON DATABASE ' || quote_ident(current_database()) || ' TO demandlens_ro';
END $$;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA analytics TO demandlens_ro;
GRANT SELECT ON analytics.weekly_sales, analytics.product_summary, analytics.forecast_next_week TO demandlens_ro;
"""


def upgrade() -> None:
    for script in (TABLES, VIEWS, PERMISSIONS):
        op.get_bind().exec_driver_sql(script)


def downgrade() -> None:
    raise NotImplementedError("첫 버전이라 되돌릴 이전 구조가 없다. DB를 초기화한다.")
