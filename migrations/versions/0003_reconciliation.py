"""Reconciliation tables: reconciliation_runs, settlement_records, reconciliation_mismatches.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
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
            CONSTRAINT ck_recon_status_valid
                CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
            CONSTRAINT uq_recon_source_hash UNIQUE (source_name, file_sha256)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE settlement_records (
            id BIGSERIAL PRIMARY KEY,
            run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
            external_ref TEXT NOT NULL,
            amount_minor BIGINT NOT NULL,
            settled_at TIMESTAMPTZ NOT NULL,
            CONSTRAINT ck_settlement_amount_positive CHECK (amount_minor > 0)
        )
        """
    )
    op.execute("CREATE INDEX ix_settlement_run_ref ON settlement_records (run_id, external_ref)")

    op.execute(
        """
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
                CHECK (mismatch_type IN (
                    'MISSING_IN_LEDGER', 'MISSING_IN_SETTLEMENT', 'AMOUNT_DIFF'
                ))
        )
        """
    )
    op.execute("CREATE INDEX ix_mismatches_run_id ON reconciliation_mismatches (run_id)")
    op.execute("CREATE INDEX ix_mismatches_type ON reconciliation_mismatches (mismatch_type)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS reconciliation_mismatches")
    op.execute("DROP TABLE IF EXISTS settlement_records")
    op.execute("DROP TABLE IF EXISTS reconciliation_runs")
