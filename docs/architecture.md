# LedgerFlow Architecture

## Layered Design (Ports & Adapters)
Imports strictly point inward:
- `interfaces/` (FastAPI, CLI) → `application/` → `domain/`
- `adapters/` (PostgreSQL, streaming CSV, Clock) → `ports/` (Protocols)
- `domain/` is **pure Python**, enforced automatically by `tests/unit/test_architecture.py` using AST inspection.

## Core Data Flows

### 1. Idempotent Event Ingestion (`POST /v1/events`)
1. Validate payload with Pydantic v2 (strict integer paise `> 0`, UPI handle regex, `INR` currency).
2. Check pending backlog against `INGEST_HIGH_WATERMARK` → shed early with `503 Retry-After`.
3. Compute canonical SHA-256 hash of request body.
4. Execute `INSERT INTO events ... ON CONFLICT (idempotency_key) DO NOTHING RETURNING id`:
   - If inserted: write `idempotency_keys` + first `event_transitions` row (`NULL → RECEIVED`) in the same transaction; return `202 Accepted`.
   - If conflict: under `READ COMMITTED`, PostgreSQL waits until the winning transaction commits/rolls back. Then we read the committed `idempotency_keys` record. Same hash → `200 OK` + `Idempotent-Replay: true`. Different hash → `409 Conflict`.

### 2. Async Worker Pool & Lease Recovery
- **Claimer**: single task runs CTE `SELECT ... FOR UPDATE SKIP LOCKED` and updates claimed rows to `PROCESSING` with `locked_by`, `locked_until`, and `attempts + 1`. Pushes into bounded `asyncio.Queue(maxsize=QUEUE_MAXSIZE)`. Blocking `put()` creates natural backpressure.
- **Pool**: `WORKER_CONCURRENCY` tasks guarded by `asyncio.Semaphore` and per-event `asyncio.timeout`.
- **Posting**: single transaction verifies `status='PROCESSING' AND locked_by=$worker FOR UPDATE`. If 0 rows, lease was lost → abort silently. Otherwise inserts balanced `DEBIT` + `CREDIT` rows and marks `POSTED`.
- **Reaper**: periodic loop returns expired `PROCESSING` rows (`locked_until < now()`) to `RECEIVED`.

### 3. Reconciliation Engine
1. Stream CSV while computing SHA-256 digest (constant memory).
2. Check `UNIQUE(source_name, file_sha256)` hash guard.
3. Acquire non-blocking PostgreSQL session advisory lock (`pg_try_advisory_lock`).
4. Bulk insert settlement records in chunks of 5,000.
5. Run one SQL `FULL OUTER JOIN` matching `events.idempotency_key = settlement_records.external_ref` with `created_at <= as_of` and tolerance cutoff.
6. Release advisory lock in `finally`; mark run `FAILED` on exception.
