# Failure Modes & Mitigations

Every row maps a concrete failure mode to its detection mechanism, protection, and passing automated test.

| Failure Mode | Detection | Protection | Proving Test |
|---|---|---|---|
| Duplicate retry storm | `Idempotency-Key` unique conflict | Atomic `ON CONFLICT DO NOTHING` + canonical SHA-256 hash | `test_50_identical_concurrent_requests_create_one_event` |
| Key reused with tampered payload | Request hash mismatch | Return `409 Conflict` | `test_50_conflicting_concurrent_requests_one_winner` |
| Partial DB write before commit | Transaction exception | `UnitOfWork` rolls back automatically on exit without commit | `test_uow_rollback_leaves_no_partial_rows` |
| Ingestion overload | Pending `RECEIVED` ≥ high watermark | Early load shedding `503` + `Retry-After` | `test_ingest_event_unit_outcomes` |
| Two workers claim same event | Row lock contention | `FOR UPDATE SKIP LOCKED` CTE + lease | `test_four_workers_200_events_zero_overlap_and_backpressure` |
| Worker queue overflow | `queue.qsize() >= maxsize` | Bounded `asyncio.Queue` backpressure | `test_four_workers_200_events_zero_overlap_and_backpressure` |
| Slow worker wakes after lease expiry | `locked_by` mismatch | Re-check ownership `FOR UPDATE` before posting | `test_lease_expiry_takeover_prevents_slow_worker_overwrite` |
| Poison / blocked account event | `PermanentError` | Immediate routing to DLQ on first failure | `test_poison_event_goes_to_dlq_and_replay_succeeds` |
| Transient bank timeout | `RetryableError` | Full-jitter exponential backoff up to `MAX_ATTEMPTS`, then DLQ | `test_retryable_error_exhausts_attempts_then_dlq` |
| Duplicate DLQ rows after failed replay | `UNIQUE(event_id)` constraint | Upsert on conflict + `replay_count` tracking (migration `0009`) | `test_dlq_has_strictly_one_row_per_event_after_failed_replay`, `test_migration_0009_deduplicates_dlq_and_sets_replay_count` |
| Ledger row mutation / truncation | PL/pgSQL trigger error | Triggers block `UPDATE`, `DELETE`, and `TRUNCATE` | `test_ledger_unique_and_append_only_triggers` |
| Float or negative money | Pydantic + `Money` + DB `CHECK` | Strict `int` paise + `CHECK (amount_minor > 0)` | `test_rejects_float_and_bool`, `test_non_positive_amount_rejected` |
| Duplicate settlement file upload | SHA-256 lookup | `UNIQUE(source_name, file_sha256)` | `test_reconciliation_mismatch_types_hash_guard_and_lock` |
| Concurrent reconciliation runs | `pg_try_advisory_lock` | Second run raises `AlreadyRunningError` cleanly | `test_reconciliation_mismatch_types_hash_guard_and_lock` |
| Database unreachable | `/ready` health probe | Returns `503 not_ready`; workers catch & back off | `test_ready_returns_503_when_db_down_and_500_hides_stack_trace` |
| Internal exception leak | FastAPI exception handler | Returns generic `500 INTERNAL_ERROR` (no stack trace) | `test_ready_returns_503_when_db_down_and_500_hides_stack_trace` |
| Unauthenticated write access | `X-Admin-Key` check | Constant-time `hmac.compare_digest` returns `401` | `test_admin_key_protection` |
| Model feature schema drift | Registry metadata check | Refuse loading model with mismatched feature tuple | `test_registry_hash_and_schema_guard` |
| Low-sample drift false alarm | `len < min_samples` | Return `psi=None` and `INSUFFICIENT_DATA` | `test_psi_insufficient_data_returns_none` |
| Pure domain coupling regression | AST import scan | Fail CI if `domain/` imports infra/frameworks | `test_domain_has_no_forbidden_imports` |
