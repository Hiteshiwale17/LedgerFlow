# LedgerFlow Interview Notes

## 30-Second Pitch
"I built LedgerFlow, a UPI-style payment ingestion and reconciliation engine in Python, FastAPI, PostgreSQL, and React. It guarantees effectively-once double-entry ledger posting using atomic `ON CONFLICT DO NOTHING` idempotency, `FOR UPDATE SKIP LOCKED` async workers with leases and full-jitter DLQ retries, and SQL `FULL OUTER JOIN` bank reconciliation. On top of that, it flags suspicious mismatches with a time-split `IsolationForest` evaluated across 5 seeds against simple baselines, monitors data drift with PSI, and includes a live SSE dashboard and traffic simulator."

## 2-Minute Walkthrough Script
1. **Problem:** Payment webhooks get retried, workers crash mid-flight, and bank settlement files arrive with discrepancies. Floats cause rounding drift and duplicate writes corrupt balances.
2. **Architecture:** Layered ports & adapters (`domain/` is pure Python, enforced by an AST test). PostgreSQL is the single source of truth — three processes share it: API (FastAPI + SSE), Worker (claimer + pool + reaper), and CLI (`ledgerflow`).
3. **Correctness:** Ingestion uses `INSERT ... ON CONFLICT DO NOTHING` with canonical SHA-256 request hashing (`202` new, `200` replay, `409` conflict, `503` overload). Ledger entries are `BIGINT` paise with `UNIQUE(event_id, direction)` and PL/pgSQL triggers blocking `UPDATE`/`DELETE`/`TRUNCATE`.
4. **Resilience:** Workers claim via `FOR UPDATE SKIP LOCKED` into a bounded `asyncio.Queue`, check lease ownership before posting, use full-jitter exponential backoff, route poison messages to DLQ (`UNIQUE(event_id)` + `replay_count`), and recover crashed workers via a reaper.
5. **Reconciliation & ML:** Streaming CSV reader computes SHA-256, acquires an advisory lock, bulk-inserts chunks, and runs one SQL `FULL OUTER JOIN`. Mismatches are scored by `IsolationForest` trained on a strict chronological 70/30 split and compared against `flag-all` and `diff_ratio > 0.8` baselines across 5 seeds. PSI monitors drift with an honest `INSUFFICIENT_DATA` guard.
6. **Product:** React 18 + TypeScript dashboard with light/dark themes, real-time SSE + 5s polling fallback, event timeline drawer, DLQ replay UI, CSV drag-and-drop reconciliation, and a one-click Simulator.

---

## M1 – M6 Interview Q&As (5 per milestone)

### M1: Domain, Money & Schema
1. **Why never use `float` for money?** Binary floats cannot represent `0.10` or `0.20` exactly, causing rounding drift. `BIGINT` paise stays exact everywhere.
2. **Why `MappingProxyType` for state transitions?** It makes the transition table read-only at runtime so no code can accidentally mutate legal transitions.
3. **Why a PL/pgSQL trigger instead of `REVOKE UPDATE, DELETE`?** `REVOKE` does not stop the table owner; triggers block everyone including owner connections.
4. **Why test with Hypothesis?** Property-based testing generates hundreds of edge inputs automatically (huge retry exponents, random transition sequences) instead of only hand-picked cases.
5. **How do you guarantee `domain/` stays pure Python?** `tests/unit/test_architecture.py` parses every file in `domain/` with Python's `ast` module and fails on forbidden imports (`sqlalchemy`, `fastapi`, etc.).

### M2: Ingestion & Idempotency
1. **Why `ON CONFLICT DO NOTHING` instead of check-then-insert?** Check-then-insert races under concurrent requests. `ON CONFLICT` serializes atomically on PostgreSQL's unique index.
2. **Under `READ COMMITTED`, what happens when request B hits a conflict while A hasn't committed yet?** PostgreSQL blocks B until A commits or rolls back, so B's follow-up `SELECT` sees A's committed response and hash reliably.
3. **What is the difference between `200`, `202`, and `409`?** `202` = newly accepted event; `200` with `Idempotent-Replay: true` = exact duplicate replay; `409` = same key reused with a different request payload.
4. **Why use `hmac.compare_digest` for `X-Admin-Key`?** Standard `==` short-circuits on the first mismatching byte, enabling timing side-channel attacks.
5. **Why keyset pagination instead of `OFFSET`?** `OFFSET` scans and discards skipped rows (slow on deep pages) and duplicates/skips rows during concurrent inserts. Keyset on `(received_at, id)` stays O(log N) and stable.

### M3: Async Workers, Leases & DLQ
1. **What does `FOR UPDATE SKIP LOCKED` do?** Locks picked rows so other workers skip them immediately without waiting, giving lock-free horizontal scaling across workers.
2. **How do you stop a slow worker from overwriting a recovered event?** Before posting, it runs `SELECT ... FOR UPDATE WHERE id=$1 AND status='PROCESSING' AND locked_by=$worker_id`. Zero rows means lease lost — abort silently.
3. **Why full-jitter exponential backoff?** Plain `2^attempt` causes synchronized retry storms ("thundering herd") when an outage ends; jitter spreads retries across `[0, min(cap, base * 2^attempt)]`.
4. **Why a bounded `asyncio.Queue`?** Unbounded queues cause OOM crashes during spikes. Blocking `put()` applies backpressure so the claimer stops pulling from Postgres.
5. **What bug caused duplicate DLQ rows and how did you fix it?** Calling `record_replay_outcome()` AND unconditionally calling `dlq.insert()` on re-failure doubled 31 events into 62 rows. Fixed with migration `0009` (`UNIQUE(event_id)` + `replay_count`) and upsert-on-conflict.

### M4: Reconciliation, Simulator, SSE & CLI
1. **Why stream settlement CSVs instead of loading them into pandas?** Streaming keeps memory O(1) for huge bank files (hundreds of thousands of rows) while computing SHA-256 incrementally.
2. **Why both SHA-256 hash guard AND advisory lock?** Hash guard stops the same file from creating duplicate runs ever; advisory lock stops two *different* files from reconciling simultaneously.
3. **Why SSE instead of WebSockets?** Dashboard updates are unidirectional (server → browser); SSE works cleanly over HTTP, auto-reconnects, and uses one shared broadcaster task.
4. **Why did the simulator only hit ~15/s before?** Sequential `await ingest.execute()` serialized every ~40ms DB insert. Switching to deadline pacing + bounded `asyncio.Semaphore` concurrency fixed it to hit within ±10% of target.
5. **What does `ledgerflow doctor` verify?** Live DB connectivity, Alembic revision `0009`, append-only triggers, `UNIQUE(event_id)`, ledger balance (`DR = CR`), zero DLQ duplicates, built `web/dist`, and ML model artifact.

### M5: React Frontend & UX
1. **How do you avoid a light/dark theme flash on page load?** A tiny inline script in `index.html` reads `localStorage` and sets `.dark` on `<html>` before React mounts.
2. **Where is the admin key stored?** In `sessionStorage` only (cleared when the tab closes), never `localStorage` or code.
3. **How does the frontend stay live if SSE drops?** `useLiveStream` reconnects with exponential backoff AND starts a 5s polling fallback to `/v1/stats/overview`.
4. **Why format paise → INR only in the UI?** Keeps backend/DB/JSON strictly integer minor units with zero floating-point ambiguity.
5. **Why show gaps in the latency chart?** Flat-lining `0 ms` or carrying forward old latency during idle windows misleads operators; `null` with `connectNulls={false}` shows reality honestly.

### M6: ML Anomaly Detection & PSI Drift
1. **Why chronological 70/30 split instead of random split?** Random splits leak future transactions into training, inflating offline metrics unrealistically on time-ordered financial data.
2. **Why evaluate on 5 seeds with baselines?** Single seeds fluctuate on small (~4%) anomaly counts; mean ± std across 5 seeds compared against `flag-all` and `diff_ratio > 0.8` shows genuine lift.
3. **Why did naive `diff_ratio > 0.8` score poorly on the harder dataset?** Legitimate large partial settlements trigger false positives while subtle small-diff skimming anomalies (`3–15%`) are missed completely.
4. **Why return `INSUFFICIENT_DATA` for PSI?** Computing PSI on tiny windows produces wild noise; enforcing `min_samples=30` (`10` for rate buckets) prevents misleading alerts.
5. **Why content-hash the model filename?** Gives immutable lineage (`model_version` stored on every score row) and refuses loading artifacts with a mismatched feature schema.

---

## Questions to Ask the Interviewer
- How do you handle idempotency key retention and replay workflows when upstream banks resend batches days later?
- At your current event volume, where is the bottleneck — DB lock contention, serialization, or downstream partner latency?
- How do you monitor model/data drift in production when ground-truth chargeback labels arrive weeks after a transaction?

## Honest Limitations (What This Project Does NOT Prove)
- Uses synthetic UPI-style events and synthetic anomaly labels — real fraud requires domain feature engineering, graph features, and analyst feedback loops.
- Single-node PostgreSQL queue is verified locally on PostgreSQL 19 (Docker/CI pinned to 16); true multi-region payment networks require Kafka/sharding and strict HA failover testing.
- Local Docker build, Lighthouse CLI, `pip-audit`, and Playwright video/GIF were not run on this machine because those tools are not installed locally.
