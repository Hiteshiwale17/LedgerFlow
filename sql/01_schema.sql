-- LedgerFlow Complete PostgreSQL Schema (matches Alembic migrations 0001 -> 0009)
--
-- Step 0 (run while connected to the default 'postgres' database):
--   CREATE DATABASE ledgerflow;
--   CREATE DATABASE ledgerflow_test;
--
-- Step 1: Switch connection to 'ledgerflow' and run this entire script in pgAdmin / psql.
-- (Alternatively, just run `python -m alembic upgrade head` from the terminal.)

BEGIN;

CREATE TABLE IF NOT EXISTS alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- 0001: Core schema
CREATE TYPE event_status AS ENUM ('RECEIVED', 'PROCESSING', 'POSTED', 'DLQ');
CREATE TYPE entry_direction AS ENUM ('DEBIT', 'CREDIT');

CREATE TABLE events (
    id UUID PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    payer_account TEXT NOT NULL,
    payee_account TEXT NOT NULL,
    amount_minor BIGINT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status event_status NOT NULL DEFAULT 'RECEIVED',
    attempts INT NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error TEXT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    locked_by TEXT,
    locked_until TIMESTAMPTZ,
    version INT NOT NULL DEFAULT 0,
    CONSTRAINT ck_events_amount_positive CHECK (amount_minor > 0),
    CONSTRAINT ck_events_currency_len CHECK (char_length(currency) = 3),
    CONSTRAINT ck_events_type_valid CHECK (event_type IN ('PAYMENT', 'REFUND', 'REVERSAL')),
    CONSTRAINT ck_events_attempts_non_negative CHECK (attempts >= 0)
);

CREATE INDEX ix_events_received_at ON events (received_at);
CREATE INDEX ix_events_status ON events (status);
-- 0002: Worker lease partial indexes
CREATE INDEX ix_events_claim_ready ON events (next_attempt_at) WHERE status = 'RECEIVED';
CREATE INDEX ix_events_lease_expiry ON events (locked_until) WHERE status = 'PROCESSING';

CREATE TABLE idempotency_keys (
    key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    response JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE ledger_entries (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    account TEXT NOT NULL,
    direction entry_direction NOT NULL,
    amount_minor BIGINT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_ledger_amount_positive CHECK (amount_minor > 0),
    CONSTRAINT uq_ledger_event_direction UNIQUE (event_id, direction)
);

CREATE INDEX ix_ledger_created_at ON ledger_entries (created_at);
CREATE INDEX ix_ledger_account ON ledger_entries (account);

CREATE TABLE dead_letter_events (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    error TEXT NOT NULL,
    attempts INT NOT NULL,
    failed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    replayed_at TIMESTAMPTZ,
    replay_result TEXT,
    replay_count INT NOT NULL DEFAULT 0,
    CONSTRAINT uq_dlq_event_id UNIQUE (event_id),
    CONSTRAINT ck_dlq_replay_result_valid
        CHECK (replay_result IS NULL OR replay_result IN ('SUCCESS', 'FAILED'))
);

CREATE INDEX ix_dlq_event_id ON dead_letter_events (event_id);
CREATE INDEX ix_dlq_failed_at ON dead_letter_events (failed_at);

CREATE TABLE metrics_snapshots (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    ingested BIGINT NOT NULL DEFAULT 0,
    posted BIGINT NOT NULL DEFAULT 0,
    retried BIGINT NOT NULL DEFAULT 0,
    dlq BIGINT NOT NULL DEFAULT 0,
    queue_depth INT NOT NULL DEFAULT 0,
    p50_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    p95_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    p99_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    duplicates_served BIGINT NOT NULL DEFAULT 0
);

CREATE INDEX ix_metrics_snapshots_ts ON metrics_snapshots (ts);

-- 0003: Reconciliation tables
CREATE TABLE reconciliation_runs (
    id UUID PRIMARY KEY,
    source_name TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    as_of TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    total_matched INT NOT NULL DEFAULT 0,
    total_mismatch INT NOT NULL DEFAULT 0,
    CONSTRAINT ck_recon_status_valid CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
    CONSTRAINT uq_recon_source_hash UNIQUE (source_name, file_sha256)
);

CREATE TABLE settlement_records (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    external_ref TEXT NOT NULL,
    amount_minor BIGINT NOT NULL,
    settled_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT ck_settlement_amount_positive CHECK (amount_minor > 0)
);

CREATE INDEX ix_settlement_run_ref ON settlement_records (run_id, external_ref);

CREATE TABLE reconciliation_mismatches (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    event_id UUID REFERENCES events(id) ON DELETE SET NULL,
    external_ref TEXT,
    mismatch_type TEXT NOT NULL,
    ledger_amount BIGINT,
    settled_amount BIGINT,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_mismatch_type_valid
        CHECK (mismatch_type IN ('MISSING_IN_LEDGER', 'MISSING_IN_SETTLEMENT', 'AMOUNT_DIFF'))
);

CREATE INDEX ix_mismatches_run_id ON reconciliation_mismatches (run_id);
CREATE INDEX ix_mismatches_type ON reconciliation_mismatches (mismatch_type);

-- 0004: ML anomaly & drift tables
CREATE TABLE anomaly_scores (
    id BIGSERIAL PRIMARY KEY,
    mismatch_id BIGINT NOT NULL REFERENCES reconciliation_mismatches(id) ON DELETE CASCADE,
    model_version TEXT NOT NULL,
    score DOUBLE PRECISION NOT NULL,
    is_anomaly BOOLEAN NOT NULL,
    scored_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_anomaly_mismatch_model UNIQUE (mismatch_id, model_version)
);

CREATE INDEX ix_anomaly_mismatch_id ON anomaly_scores (mismatch_id);

CREATE TABLE anomaly_labels (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    mismatch_id BIGINT REFERENCES reconciliation_mismatches(id) ON DELETE CASCADE,
    label INT NOT NULL,
    kind TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_anomaly_labels_event_id ON anomaly_labels (event_id);
CREATE INDEX ix_anomaly_labels_mismatch_id ON anomaly_labels (mismatch_id);

CREATE TABLE drift_reports (
    id BIGSERIAL PRIMARY KEY,
    feature TEXT NOT NULL,
    psi DOUBLE PRECISION,
    status TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,
    baseline_hist JSONB NOT NULL DEFAULT '[]'::jsonb,
    current_hist JSONB NOT NULL DEFAULT '[]'::jsonb,
    bin_edges JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_drift_status_valid
        CHECK (status IN ('STABLE', 'WARNING', 'DRIFT', 'INSUFFICIENT_DATA'))
);

CREATE INDEX ix_drift_feature_created ON drift_reports (feature, created_at);

-- 0005: Append-only ledger triggers (blocks UPDATE, DELETE, and TRUNCATE)
CREATE OR REPLACE FUNCTION prevent_ledger_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'ledger_entries is append-only: % is forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_ledger_no_update_delete
BEFORE UPDATE OR DELETE ON ledger_entries
FOR EACH ROW EXECUTE FUNCTION prevent_ledger_mutation();

CREATE TRIGGER trg_ledger_no_truncate
BEFORE TRUNCATE ON ledger_entries
FOR EACH STATEMENT EXECUTE FUNCTION prevent_ledger_mutation();

-- 0006: Event transitions timeline table
CREATE TABLE event_transitions (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    reason TEXT,
    worker_id TEXT,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_event_transitions_event_at ON event_transitions (event_id, at);

-- 0007: Worker heartbeats table
CREATE TABLE worker_heartbeats (
    worker_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    last_seen TIMESTAMPTZ NOT NULL,
    processed_count BIGINT NOT NULL DEFAULT 0,
    pid INT NOT NULL
);

-- 0008: Runtime settings table (live chaos rates & simulator state)
CREATE TABLE runtime_settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Record Alembic revision so `alembic current` shows 0009 (head)
DELETE FROM alembic_version;
INSERT INTO alembic_version (version_num) VALUES ('0009');

COMMIT;
