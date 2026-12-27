"""Event transitions table powering the UI event timeline.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE event_transitions (
            id BIGSERIAL PRIMARY KEY,
            event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            from_status TEXT,
            to_status TEXT NOT NULL,
            reason TEXT,
            worker_id TEXT,
            at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_event_transitions_event_at ON event_transitions (event_id, at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS event_transitions")
