# ADR 0004: Trigger-Based Append-Only Ledger

- **Status:** Accepted
- **Context:** SQL `REVOKE UPDATE, DELETE` does not block the table owner, so admin or migration connections could still accidentally mutate posted money rows.
- **Decision:** Attach PL/pgSQL triggers on `ledger_entries` raising an exception on `UPDATE`, `DELETE` (row-level), and `TRUNCATE` (statement-level). Corrections are posted as new `REVERSAL` events.
- **Consequences:** Database enforces accounting immutability even against application bugs and owner sessions.
