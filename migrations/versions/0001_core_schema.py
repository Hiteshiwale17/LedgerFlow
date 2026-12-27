"""Core schema: enums, events, idempotency_keys, ledger_entries, DLQ, metrics_snapshots.

Revision ID: 0001
Revises:
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE TYPE event_status AS ENUM ('RECEIVED', 'PROCESSING', 'POSTED', 'DLQ')")
    op.execute("CREATE TYPE entry_direction AS ENUM ('DEBIT', 'CREDIT')")

    op.execute(
        """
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
            CONSTRAINT ck_events_amount_positive CHECK (amount_minor > 0),
            CONSTRAINT ck_events_currency_len CHECK (char_length(currency) = 3),
            CONSTRAINT ck_events_type_valid CHECK (event_type IN ('PAYMENT', 'REFUND', 'REVERSAL')),
            CONSTRAINT ck_events_attempts_non_negative CHECK (attempts >= 0)
        )
        """
    )
    op.execute("CREATE INDEX ix_events_received_at ON events (received_at)")
    op.execute("CREATE INDEX ix_events_status ON events (status)")

    op.execute(
        """
        CREATE TABLE idempotency_keys (
            key TEXT PRIMARY KEY,
            request_hash TEXT NOT NULL,
            event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            response JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL
        )
        """
    )

    op.execute(
        """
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
        )
        """
    )
    op.execute("CREATE INDEX ix_ledger_created_at ON ledger_entries (created_at)")
    op.execute("CREATE INDEX ix_ledger_account ON ledger_entries (account)")

    op.execute(
        """
        CREATE TABLE dead_letter_events (
            id BIGSERIAL PRIMARY KEY,
            event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            error TEXT NOT NULL,
            attempts INT NOT NULL,
            failed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            replayed_at TIMESTAMPTZ,
            replay_result TEXT,
            CONSTRAINT ck_dlq_replay_result_valid
                CHECK (replay_result IS NULL OR replay_result IN ('SUCCESS', 'FAILED'))
        )
        """
    )
    op.execute("CREATE INDEX ix_dlq_event_id ON dead_letter_events (event_id)")
    op.execute("CREATE INDEX ix_dlq_failed_at ON dead_letter_events (failed_at)")

    op.execute(
        """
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
        )
        """
    )
    op.execute("CREATE INDEX ix_metrics_snapshots_ts ON metrics_snapshots (ts)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS metrics_snapshots")
    op.execute("DROP TABLE IF EXISTS dead_letter_events")
    op.execute("DROP TABLE IF EXISTS ledger_entries")
    op.execute("DROP TABLE IF EXISTS idempotency_keys")
    op.execute("DROP TABLE IF EXISTS events")
    op.execute("DROP TYPE IF EXISTS entry_direction")
    op.execute("DROP TYPE IF EXISTS event_status")
