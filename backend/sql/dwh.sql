-- dwh: 5 tables of the coursework (§4.2); hypertables are created when TimescaleDB is installed
CREATE TABLE IF NOT EXISTS sources(source_code text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS metrics(metric_code text PRIMARY KEY, name_ru text NOT NULL, unit text NOT NULL, kind text NOT NULL);
CREATE TABLE IF NOT EXISTS series(series_id bigserial PRIMARY KEY, source_code text NOT NULL REFERENCES sources, metric_code text NOT NULL REFERENCES metrics,
  company_id bigint, series_type text NOT NULL CHECK (series_type IN ('financial','market','macro')), grain text NOT NULL,
  entity_key text NOT NULL, source_series_key text NOT NULL, is_demo boolean NOT NULL DEFAULT false,
  UNIQUE(source_code, source_series_key), UNIQUE(series_id, series_type), CHECK (series_type<>'financial' OR company_id IS NOT NULL));
CREATE INDEX IF NOT EXISTS series_lookup ON series(company_id, metric_code, grain);
CREATE TABLE IF NOT EXISTS dated_observations(series_id bigint, series_type text NOT NULL CHECK (series_type IN ('financial','macro')),
  observed_on date, value numeric NOT NULL, period_start date, ingested_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(series_id, observed_on), FOREIGN KEY(series_id, series_type) REFERENCES series(series_id, series_type));
CREATE TABLE IF NOT EXISTS market_observations(series_id bigint, series_type text NOT NULL CHECK (series_type='market'),
  observed_at timestamptz, value numeric NOT NULL, PRIMARY KEY(series_id, observed_at),
  FOREIGN KEY(series_id, series_type) REFERENCES series(series_id, series_type));
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name='timescaledb') THEN
    CREATE EXTENSION IF NOT EXISTS timescaledb;
    PERFORM create_hypertable('dated_observations','observed_on', if_not_exists=>true, migrate_data=>true);
    PERFORM create_hypertable('market_observations','observed_at', if_not_exists=>true, migrate_data=>true);
  END IF;
END $$;

-- In demo, manual observations take precedence without overwriting the seed.
CREATE OR REPLACE VIEW demo_monthly_financial AS
SELECT DISTINCT ON (s.company_id, s.metric_code, o.observed_on)
  s.company_id, s.metric_code, o.observed_on, o.value, s.is_demo
FROM series s JOIN dated_observations o USING(series_id)
WHERE s.series_type='financial' AND s.grain='month' AND s.is_demo
ORDER BY s.company_id, s.metric_code, o.observed_on,
  (s.source_code='manual_upload') DESC, o.ingested_at DESC, s.series_id DESC;

ALTER TABLE dated_observations ADD COLUMN IF NOT EXISTS available_on date;
ALTER TABLE market_observations ADD COLUMN IF NOT EXISTS ingested_at timestamptz NOT NULL DEFAULT now();
CREATE OR REPLACE VIEW live_yearly_financial AS
SELECT s.company_id, s.metric_code, o.observed_on, o.value, s.is_demo,
       s.source_code, s.grain, o.ingested_at, o.period_start, o.available_on
FROM series s JOIN dated_observations o USING(series_id)
WHERE s.series_type='financial' AND s.grain='year' AND NOT s.is_demo AND s.source_code='rfsd_dataset';
CREATE TABLE IF NOT EXISTS import_checkpoints(
  source_code text NOT NULL REFERENCES sources, partition_key text NOT NULL,
  revision text NOT NULL, PRIMARY KEY(source_code, partition_key)
);
