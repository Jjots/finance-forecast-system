-- db_main: 10 base tables of the coursework ER model (§4.2) + 3 service tables
CREATE TABLE IF NOT EXISTS roles(role_code text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS role_permissions(role_code text REFERENCES roles, permission_code text, PRIMARY KEY(role_code, permission_code));
CREATE TABLE IF NOT EXISTS users(user_id bigserial PRIMARY KEY, role_code text NOT NULL REFERENCES roles, email text NOT NULL,
  password_hash text NOT NULL, is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uq ON users(lower(email));
CREATE TABLE IF NOT EXISTS user_settings(user_id bigint PRIMARY KEY REFERENCES users, settings jsonb NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS companies(company_id bigint PRIMARY KEY, inn varchar(12) NOT NULL UNIQUE CHECK (inn ~ '^(\d{10}|\d{12})$'),
  company_name text NOT NULL, ticker text, industry text NOT NULL, is_demo boolean NOT NULL DEFAULT false);
CREATE INDEX IF NOT EXISTS companies_name_idx ON companies(lower(company_name) text_pattern_ops);
ALTER TABLE companies ADD COLUMN IF NOT EXISTS live_eligible boolean NOT NULL DEFAULT false;
-- Match existing seed entries without affecting renamed or imported companies.
UPDATE companies AS c SET company_name = names.next_name
FROM (VALUES (7, 'Демо Ритейл', 'Ритейл 01'), (8, 'Демо Агро', 'Агро 02')) AS names(id, old_name, next_name)
WHERE c.company_id = names.id AND c.is_demo AND c.company_name = names.old_name;
CREATE TABLE IF NOT EXISTS models(model_id bigserial PRIMARY KEY, company_id bigint NOT NULL REFERENCES companies, metric_code text NOT NULL,
  algorithm text NOT NULL CHECK (algorithm IN ('XGBoost','ARIMA')), step_unit text NOT NULL CHECK (step_unit IN ('day','month','quarter','year')),
  UNIQUE(company_id, metric_code, algorithm, step_unit));
CREATE TABLE IF NOT EXISTS model_versions(model_id bigint REFERENCES models, version_no int, trained_at timestamptz NOT NULL DEFAULT now(),
  artifact_ref text NOT NULL, is_active boolean NOT NULL DEFAULT false, mae numeric, rmse numeric, mape numeric,
  n_test int NOT NULL, reject_reason text, PRIMARY KEY(model_id, version_no));
CREATE UNIQUE INDEX IF NOT EXISTS one_active_version ON model_versions(model_id) WHERE is_active;
CREATE TABLE IF NOT EXISTS forecasts(forecast_id bigserial PRIMARY KEY, user_id bigint REFERENCES users, model_id bigint NOT NULL, version_no int NOT NULL,
  horizon text NOT NULL CHECK (horizon IN ('month','quarter','year')), horizon_unit text NOT NULL DEFAULT 'month',
  horizon_steps int NOT NULL CHECK (horizon_steps BETWEEN 1 AND 60), base_date date NOT NULL,
  status text NOT NULL CHECK (status IN ('pending_review','approved','rejected')), created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY(model_id, version_no) REFERENCES model_versions);
CREATE INDEX IF NOT EXISTS forecasts_model_idx ON forecasts(model_id, horizon, created_at DESC);
CREATE INDEX IF NOT EXISTS forecasts_user_idx ON forecasts(user_id, created_at DESC);
ALTER TABLE forecasts ADD COLUMN IF NOT EXISTS data_hash text;
ALTER TABLE forecasts ALTER COLUMN horizon_unit DROP DEFAULT;
UPDATE forecasts SET horizon_unit = horizon WHERE horizon_unit <> horizon;
CREATE TABLE IF NOT EXISTS forecast_points(forecast_id bigint REFERENCES forecasts, target_date date, value numeric NOT NULL,
  lower numeric, upper numeric, is_interpolated boolean NOT NULL DEFAULT false, PRIMARY KEY(forecast_id, target_date));
CREATE TABLE IF NOT EXISTS ingest_batches(batch_id uuid PRIMARY KEY, source_code text NOT NULL, status text NOT NULL CHECK (status IN ('running','succeeded','failed')),
  started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, rows_loaded int NOT NULL DEFAULT 0, error_message text,
  CHECK ((status='running') = (finished_at IS NULL)));
ALTER TABLE ingest_batches ADD COLUMN IF NOT EXISTS is_preview boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS retrain_jobs(
  job_id uuid PRIMARY KEY, actor_id bigint NOT NULL REFERENCES users, status text NOT NULL
    CHECK (status IN ('running','done','failed')), message text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running_retrain ON retrain_jobs(status) WHERE status='running';
CREATE TABLE IF NOT EXISTS forecast_jobs(
  job_id uuid PRIMARY KEY, user_id bigint NOT NULL REFERENCES users, status text NOT NULL
    CHECK (status IN ('running','done','failed')), result jsonb, error_message text,
  created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz
);
ALTER TABLE forecast_jobs ADD COLUMN IF NOT EXISTS data_mode text NOT NULL DEFAULT 'demo'
  CHECK (data_mode IN ('demo','live'));
UPDATE forecast_jobs SET data_mode='live' WHERE result->>'step_unit'='year' AND data_mode='demo';
CREATE INDEX IF NOT EXISTS forecast_jobs_owner_idx ON forecast_jobs(user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS one_running_forecast_per_user ON forecast_jobs(user_id) WHERE status='running';
-- service tables
CREATE TABLE IF NOT EXISTS refresh_sessions(session_id uuid PRIMARY KEY, user_id bigint NOT NULL REFERENCES users, token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL, revoked_at timestamptz, created_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE refresh_sessions ADD COLUMN IF NOT EXISTS is_mobile boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS forecast_reviews(review_id bigserial PRIMARY KEY, forecast_id bigint NOT NULL REFERENCES forecasts,
  reviewer_id bigint NOT NULL REFERENCES users, decision text NOT NULL CHECK (decision IN ('approved','rejected')), reason text,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS audit_log(event_id bigserial PRIMARY KEY, actor_id bigint REFERENCES users, action text NOT NULL,
  entity_type text, entity_id text, details jsonb, created_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE IF NOT EXISTS market_instruments(
  ticker text PRIMARY KEY, company_id bigint NOT NULL REFERENCES companies,
  isin text, board text NOT NULL, issuer_name text, issuer_inn text NOT NULL,
  verified_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE ingest_batches ADD COLUMN IF NOT EXISTS details jsonb NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS ingest_source_latest ON ingest_batches(source_code, started_at DESC);
ALTER TABLE retrain_jobs DROP CONSTRAINT IF EXISTS retrain_jobs_status_check;
UPDATE retrain_jobs SET status='succeeded' WHERE status='done';
ALTER TABLE retrain_jobs ADD CONSTRAINT retrain_jobs_status_check CHECK(status IN ('queued','running','retrying','succeeded','failed'));
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS data_mode text NOT NULL DEFAULT 'demo';
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'manual';
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS parameters jsonb NOT NULL DEFAULT '{}';
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS attempts int NOT NULL DEFAULT 0;
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS started_at timestamptz;
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS lease_until timestamptz;
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS token uuid;
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS published_at timestamptz;
ALTER TABLE retrain_jobs ADD COLUMN IF NOT EXISTS next_attempt_at timestamptz NOT NULL DEFAULT now();
UPDATE retrain_jobs SET status='failed', finished_at=now(), published_at=now(),
  message='Остановлено при переходе на очередь переобучения'
  WHERE status='running' AND attempts=0 AND lease_until IS NULL;
UPDATE retrain_jobs SET data_mode='live'
  WHERE data_mode='demo' AND attempts=0 AND status IN ('succeeded','failed')
    AND EXISTS (SELECT 1 FROM models WHERE step_unit='year')
    AND NOT EXISTS (SELECT 1 FROM models WHERE step_unit='month');
ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS job_id uuid REFERENCES retrain_jobs;
DROP INDEX IF EXISTS one_running_retrain;
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_retrain_per_mode ON retrain_jobs(data_mode) WHERE status IN ('queued','running','retrying');
ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS horizon_scores jsonb NOT NULL DEFAULT '{}';
