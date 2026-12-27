"""Enforce append-only ledger_entries via triggers blocking UPDATE, DELETE, and TRUNCATE.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_ledger_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'ledger_entries is append-only: % is forbidden', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_ledger_no_update_delete
        BEFORE UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION prevent_ledger_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_ledger_no_truncate
        BEFORE TRUNCATE ON ledger_entries
        FOR EACH STATEMENT EXECUTE FUNCTION prevent_ledger_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_no_truncate ON ledger_entries")
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_no_update_delete ON ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS prevent_ledger_mutation()")
