"""Worker lease columns and partial indexes on events.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE events ADD COLUMN locked_by TEXT")
    op.execute("ALTER TABLE events ADD COLUMN locked_until TIMESTAMPTZ")
    op.execute("ALTER TABLE events ADD COLUMN version INT NOT NULL DEFAULT 0")
    op.execute(
        """
        CREATE INDEX ix_events_claim_ready
        ON events (next_attempt_at)
        WHERE status = 'RECEIVED'
        """
    )
    op.execute(
        """
        CREATE INDEX ix_events_lease_expiry
        ON events (locked_until)
        WHERE status = 'PROCESSING'
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_events_lease_expiry")
    op.execute("DROP INDEX IF EXISTS ix_events_claim_ready")
    op.execute("ALTER TABLE events DROP COLUMN IF EXISTS version")
    op.execute("ALTER TABLE events DROP COLUMN IF EXISTS locked_until")
    op.execute("ALTER TABLE events DROP COLUMN IF EXISTS locked_by")
