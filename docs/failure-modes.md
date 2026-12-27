# Failure Modes & Mitigations

| Failure Mode | Detection | Protection | Proving Test |
|---|---|---|---|
| Duplicate client retry storm | `Idempotency-Key` conflict | Atomic `ON CONFLICT DO NOTHING` + canonical hash | `test_50_identical_concurrent_requests_create_one_event` |
| Same idempotency key, altered amount | Request hash mismatch | Return `409 Conflict` | `test_50_conflicting_concurrent_requests_one_winner` |
| Two workers claim same event | Row lock contention | `FOR UPDATE SKIP LOCKED` + lease | `test_two_workers_no_overlap_and_balanced_ledger` |
| Slow worker wakes after lease expiry | `locked_by` mismatch | Re-check ownership `FOR UPDATE` before posting | `test_lease_expiry_takeover_prevents_slow_worker_overwrite` |
| Worker crash mid-event | `locked_until < now()` | Lease reaper moves back to `RECEIVED` | `test_lease_expiry_takeover_prevents_slow_worker_overwrite` |
| Poison / blocked account event | `PermanentError` | Route immediately to DLQ on first failure | `test_poison_event_goes_to_dlq_and_replay_succeeds` |
| Transient upstream bank timeout | `RetryableError` | Full-jitter exponential backoff up to `MAX_ATTEMPTS`, then DLQ | `test_retryable_error_exhausts_attempts_then_dlq` |
| Accidental ledger mutation | Trigger exception | PL/pgSQL trigger blocks `UPDATE`, `DELETE`, `TRUNCATE` | `test_ledger_unique_and_append_only_triggers` |
| Negative / float money | Pydantic + DB CHECK | Strict `int` paise + `CHECK (amount_minor > 0)` | `test_non_positive_amount_rejected`, `test_rejects_float_and_bool` |
| Duplicate settlement file upload | SHA-256 lookup | `UNIQUE(source_name, file_sha256)` | `test_reconciliation_mismatch_types_hash_guard_and_lock` |
| Overlapping reconciliation runs | `pg_try_advisory_lock` | Reject second concurrent run cleanly | `test_reconciliation_mismatch_types_hash_guard_and_lock` |
| Ingestion queue overload | Pending count ≥ watermark | Early load shedding with `503 Retry-After` | `test_ingest_event_unit_outcomes` |
