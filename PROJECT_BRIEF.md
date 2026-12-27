# LedgerFlow Project Brief

## Non-Negotiable Architecture Rules
1. PostgreSQL is the single source of truth; `asyncio.Queue` is only a bounded buffer.
2. Database enforces correctness (UNIQUE, CHECK, triggers).
3. At-least-once delivery + idempotent processing = effectively-once.
4. Every stage is bounded (queue, pool, retries, API load); overload sheds early with 503.
5. Layered ports & adapters: `interfaces -> application -> domain` and `adapters -> ports`.
   `domain/` is pure Python (enforced by `tests/unit/test_architecture.py`).
6. Money is an integer in paise (`BIGINT`). Never float anywhere in DB, Python, or JSON.
7. All state-changing DB writes go through a `UnitOfWork`.
8. Never swallow exceptions; classify as `RetryableError` or `PermanentError`.
9. Ledger is append-only (enforced by PostgreSQL trigger blocking UPDATE/DELETE/TRUNCATE).
10. Time uses an injectable `Clock` for deterministic testing.
11. Strict typing (`mypy --strict`) and `ruff` clean.
