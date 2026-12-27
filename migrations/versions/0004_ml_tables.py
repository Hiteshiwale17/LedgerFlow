"""ML tables: anomaly_scores, anomaly_labels, drift_reports.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE anomaly_scores (
            id BIGSERIAL PRIMARY KEY,
            mismatch_id BIGINT NOT NULL REFERENCES reconciliation_mismatches(id) ON DELETE CASCADE,
            model_version TEXT NOT NULL,
            score DOUBLE PRECISION NOT NULL,
            is_anomaly BOOLEAN NOT NULL,
            scored_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_anomaly_mismatch_model UNIQUE (mismatch_id, model_version)
        )
        """
    )
    op.execute("CREATE INDEX ix_anomaly_mismatch_id ON anomaly_scores (mismatch_id)")

    op.execute(
        """
        CREATE TABLE anomaly_labels (
            id BIGSERIAL PRIMARY KEY,
            event_id UUID REFERENCES events(id) ON DELETE CASCADE,
            mismatch_id BIGINT REFERENCES reconciliation_mismatches(id) ON DELETE CASCADE,
            label INT NOT NULL,
            kind TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_anomaly_labels_event_id ON anomaly_labels (event_id)")
    op.execute("CREATE INDEX ix_anomaly_labels_mismatch_id ON anomaly_labels (mismatch_id)")

    op.execute(
        """
        CREATE TABLE drift_reports (
            id BIGSERIAL PRIMARY KEY,
            feature TEXT NOT NULL,
            psi DOUBLE PRECISION NOT NULL,
            status TEXT NOT NULL,
            window_start TIMESTAMPTZ NOT NULL,
            window_end TIMESTAMPTZ NOT NULL,
            baseline_hist JSONB NOT NULL DEFAULT '[]'::jsonb,
            current_hist JSONB NOT NULL DEFAULT '[]'::jsonb,
            bin_edges JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_drift_status_valid
                CHECK (status IN ('STABLE', 'WARNING', 'DRIFT'))
        )
        """
    )
    op.execute("CREATE INDEX ix_drift_feature_created ON drift_reports (feature, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS drift_reports")
    op.execute("DROP TABLE IF EXISTS anomaly_labels")
    op.execute("DROP TABLE IF EXISTS anomaly_scores")
