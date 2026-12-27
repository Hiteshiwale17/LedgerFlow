# LedgerFlow Compliance Matrix (M1 – M6)

Audit performed directly against repository code, tests, and local tool checks before M7.

| Requirement | Milestone | Status | Evidence | Planned fix |
|---|---|---|---|---|
| Enums are `StrEnum` | M1 | Done | `src/ledgerflow/domain/enums.py` (`EventStatus`, `EventType`, `Direction`, `MismatchType`, `ReplayResult`, `ReconStatus`, `DriftStatus`) | — |
| `Money` rejects `float` & `bool`; `format_inr` gives `₹1,23,456.50` | M1 | Done | `src/ledgerflow/domain/money.py`, `tests/unit/test_money.py` | — |
| State transitions immutable `MappingProxyType`; overflow-safe backoff | M1 | Done | `src/ledgerflow/domain/state_machine.py`, `src/ledgerflow/domain/retry_policy.py` | — |
| Generic `Result` type; `ports/` Protocols with docstrings | M1 | Done | `src/ledgerflow/domain/result.py`, `src/ledgerflow/ports/*.py` | — |
| Migrations `0001`, `0002`, `0005` downgrade/upgrade round-trip | M1 | Done | Verified `alembic downgrade base` → `upgrade head` on PostgreSQL 19 | Re-verify in Step 1.3 |
| Ledger trigger blocks `UPDATE`, `DELETE`, `TRUNCATE` | M1 | Done | `migrations/versions/0005_ledger_append_only.py`, `test_ledger_unique_and_append_only_triggers` | — |
| `postgres://` and `postgresql://` normalized to `postgresql+asyncpg://` | M1 | Done | `src/ledgerflow/config.py`, `test_normalize_database_url` | — |
| `Makefile` targets, `.pre-commit-config.yaml`, deterministic generator | M1 | Done | `Makefile`, `.pre-commit-config.yaml`, `test_generator_determinism` | — |
| Architecture AST test + Hypothesis property tests | M1 | Done | `tests/unit/test_architecture.py`, `tests/property/test_properties.py` | — |
| `event_transitions` written on every status change | M2 | Done | `src/ledgerflow/adapters/postgres/event_repo.py` (`insert_if_absent`, `claim_batch`, `mark_posted`, `release_for_retry`, `move_to_dlq`, `reap_expired`, `reset_for_replay`) | — |
| `POST /v1/events`: 202, 200+`Idempotent-Replay`, 409, 422, 503+`Retry-After` | M2 | Done | `routers/events.py`, `errors.py`, `test_ingest_idempotency_validation_pagination_and_correlation`, `test_ingest_event_unit_outcomes` | — |
| Error format `{error:{code,message,details}}`, no stack traces on 500 | M2 | Done | `src/ledgerflow/interfaces/api/errors.py`, `test_ready_returns_503_when_db_down_and_500_hides_stack_trace` | — |
| Correlation ID in request, response, logs; constant-time `X-Admin-Key` | M2 | Done | `middleware.py`, `deps.py` (`hmac.compare_digest`), `test_admin_key_protection` | — |
| Keyset pagination `(received_at, id)`; `/health` 200; `/ready` 503 when DB down | M2 | Done | `event_repo.py`, `routers/health.py`, `test_ready_returns_503_when_db_down_and_500_hides_stack_trace` | — |
| 50 concurrent identical/conflicting tests + rollback test | M2 | Done | `test_50_identical_concurrent_requests_create_one_event`, `test_50_conflicting_concurrent_requests_one_winner`, `test_uow_rollback_leaves_no_partial_rows` | — |
| Claim `FOR UPDATE SKIP LOCKED` CTE; bounded queue, semaphore, timeout | M3 | Done | `event_repo.py`, `workers/claimer.py`, `workers/pool.py` | — |
| Posting checks `locked_by` and returns `False` on lost lease | M3 | Done | `event_repo.py`, `test_lease_expiry_takeover_prevents_slow_worker_overwrite` | — |
| Reaper + graceful shutdown order | M3 | Done | `workers/reaper.py`, `workers/runner.py` | — |
| `worker_id` `hostname-pid-uuid`, heartbeats, 5s `metrics_snapshots`, `WORKER_EMBEDDED` | M3 | Done | `workers/runner.py`, `interfaces/api/app.py` | — |
| DLQ replay safe twice + `UNIQUE(event_id)` + `replay_count` | M3 | Done | `migrations/versions/0009_*.py`, `test_dlq_has_strictly_one_row_per_event_after_failed_replay`, `test_migration_0009_deduplicates_dlq_and_sets_replay_count` | — |
| 4 workers test + backpressure probe | M3 | Done | `test_four_workers_200_events_zero_overlap_and_backpressure` (4 workers, 200 events, zero overlap, queue bound <= 5) | — |
| Coverage gate at 85% | M3 | Done | `pyproject.toml` (`fail_under = 85`), last run `87.08%` | — |
| Streaming CSV reader with sha256 & bad-row line numbers | M4 | Done | `src/ledgerflow/adapters/settlement_csv.py` | — |
| Advisory lock `AlreadyRunning` + `AlreadyReconciled` hash guard | M4 | Done | `locks.py`, `reconcile.py`, `test_reconciliation_mismatch_types_hash_guard_and_lock` | — |
| `as_of` cutoff, tolerance window, 5,000-row chunks, FAILED on error | M4 | Done | `recon_repo.py`, `reconcile.py` | — |
| Stats `percentile_cont` & `date_bin` + `EXPLAIN` | M4 | Done | Implemented in `stats_repo.py`; real `EXPLAIN ANALYZE` captured in `benchmarks/results/m7_suite.md` (`0.333 ms`, `ix_events_claim_ready`) | — |
| `runtime_settings` 2s cache; simulator caps, presets, settlement generator | M4 | Done | `workers/processor_default.py`, `application/simulator.py`, `test_simulator_pacing.py` | — |
| SSE single shared broadcaster with disconnect cleanup | M4 | Done | `interfaces/api/routers/stream.py` | — |
| `/metrics` Prometheus + configurable rate limiting | M4 | Done | `routers/health.py`, `middleware.py` (`TokenBucketRateLimiter`) | — |
| CLI commands including `doctor` + exit codes 0, 1, 2, 3 | M4 | Done | `src/ledgerflow/interfaces/cli.py` (`ledgerflow doctor` 8/8 PASS on live DB) | — |
| Pure parameterized SQL (no f-strings in `text()`) | M4/Sec | Done | `recon_repo.py`, `stats_repo.py` refactored to pure bound parameters (`0` f-strings in `text()`) | — |
| Light/Dark/System tokens, no-flash script, toggle | M5 | Done | `web/src/styles/tokens.css`, `web/index.html`, `Layout.tsx` | — |
| Events page: status/type/date-range filters, search, column visibility, CSV export, cursor pagination, drawer | M5 | Done | `web/src/pages/EventsPage.tsx` (status, type, `datetime-local` range, column visibility dropdown, CSV export, drawer) | — |
| DLQ confirm dialogs; Reconciliation drag-and-drop, run detail, 409 messages | M5 | Done | `DlqPage.tsx`, `ReconciliationPage.tsx` (inline 409 alert banner + toast) | — |
| Global search, admin-key lock (`sessionStorage` only) | M5 | Done | `Layout.tsx`, `store/uiStore.ts` | — |
| SSE hook auto-reconnect + 5s polling fallback | M5 | Done | `web/src/hooks/useLiveStream.ts` (exponential backoff + 5s `/v1/stats/overview` polling fallback) | — |
| Skeletons, empty/error states, toasts, 404, ErrorBoundary, SPA fallback, Vitest | M5 | Done | `web/src/`, `app.py`, `app.test.tsx` (4/4 pass) | — |
| Lighthouse Performance & Accessibility scores | M5 | Unverified (tool missing) | `lighthouse` CLI not installed locally; not installed silently per global rule | Run when Lighthouse/Node global CLI is available |
| `anomaly_labels` table + strict time-based split + 5-seed harder eval | M6 | Done | `migrations/0004`, `test_anomaly_time_split_determinism_and_5seed_baselines` | — |
| Content-hash model registry + feature schema guard + idempotent scoring | M6 | Done | `ml/registry.py`, `test_registry_hash_and_schema_guard`, `test_all_api_endpoints_end_to_end` | — |
| PSI tests: identical=0, hand-built value, monotonic shift, `INSUFFICIENT_DATA` | M6 | Done | `test_psi_identical_zero_and_monotonic_shift`, `test_psi_insufficient_data_returns_none`, `test_psi_hand_built_exact_value` (`0.2747`, `DRIFT`) | — |
| Drift preset moves PSI > 0.25 and clean data stays `STABLE` | M6 | Done | `test_drift_preset_moves_psi_above_025_and_clean_stable` | — |
| `structlog` contextvars; no float money; no secrets in logs or git | Cross | Done | `observability/logging.py`, secret scan = 0 hits outside `.env`, `.env` git-ignored | — |
| Request size limit middleware | Sec | Done | `MaxBodySizeMiddleware` (1 MB non-multipart limit returning HTTP 413) in `middleware.py` & `app.py` | — |
