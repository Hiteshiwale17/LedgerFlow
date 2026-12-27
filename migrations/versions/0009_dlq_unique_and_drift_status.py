"""Deduplicate DLQ, add replay_count + UNIQUE(event_id), allow INSUFFICIENT_DATA drift.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Add replay_count column before deduplication
    op.execute("ALTER TABLE dead_letter_events ADD COLUMN replay_count INT NOT NULL DEFAULT 0")

    # 2. Preserve prior failed replay count on newest row per event_id, then delete duplicates
    op.execute(
        """
        WITH counts AS (
            SELECT event_id, COUNT(*)::INT AS total_rows
            FROM dead_letter_events
            GROUP BY event_id
        ),
        ranked AS (
            SELECT id, event_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY event_id
                       ORDER BY failed_at DESC, id DESC
                   ) AS rn
            FROM dead_letter_events
        )
        UPDATE dead_letter_events d
        SET replay_count = GREATEST(c.total_rows - 1, 0)
        FROM ranked r
        JOIN counts c ON c.event_id = r.event_id
        WHERE d.id = r.id AND r.rn = 1
        """
    )
    op.execute(
        """
        DELETE FROM dead_letter_events d
        USING (
            SELECT id
            FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY event_id
                           ORDER BY failed_at DESC, id DESC
                       ) AS rn
                FROM dead_letter_events
            ) ranked
            WHERE ranked.rn > 1
        ) dup
        WHERE d.id = dup.id
        """
    )
    op.execute(
        """
        ALTER TABLE dead_letter_events
        ADD CONSTRAINT uq_dlq_event_id UNIQUE (event_id)
        """
    )

    # 3. Allow NULL PSI and INSUFFICIENT_DATA status in drift_reports
    op.execute("ALTER TABLE drift_reports ALTER COLUMN psi DROP NOT NULL")
    op.execute("ALTER TABLE drift_reports DROP CONSTRAINT IF EXISTS ck_drift_status_valid")
    op.execute(
        """
        ALTER TABLE drift_reports
        ADD CONSTRAINT ck_drift_status_valid
            CHECK (status IN ('STABLE', 'WARNING', 'DRIFT', 'INSUFFICIENT_DATA'))
        """
    )


def downgrade() -> None:
    op.execute("UPDATE drift_reports SET psi = 0.0, status = 'STABLE' WHERE psi IS NULL")
    op.execute("ALTER TABLE drift_reports DROP CONSTRAINT IF EXISTS ck_drift_status_valid")
    op.execute(
        """
        ALTER TABLE drift_reports
        ADD CONSTRAINT ck_drift_status_valid
            CHECK (status IN ('STABLE', 'WARNING', 'DRIFT'))
        """
    )
    op.execute("ALTER TABLE drift_reports ALTER COLUMN psi SET NOT NULL")
    op.execute("ALTER TABLE dead_letter_events DROP CONSTRAINT IF EXISTS uq_dlq_event_id")
    op.execute("ALTER TABLE dead_letter_events DROP COLUMN IF EXISTS replay_count")
