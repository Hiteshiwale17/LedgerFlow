# LedgerFlow

> High-throughput UPI-style payment event ingestion, append-only double-entry ledger, bank settlement reconciliation engine, IsolationForest anomaly detector, PSI drift monitor, and real-time React dashboard.

![CI](https://img.shields.io/badge/CI-pytest%20%7C%20mypy%20%7C%20ruff%20%7C%20vitest-4F46E5)
![Python](https://img.shields.io/badge/Python-3.11%2B-0284C7)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15%2B-0D9488)
![React](https://img.shields.io/badge/React-18%20%2B%20TypeScript-64748B)
![License](https://img.shields.io/badge/License-MIT-16A34A)

## Screenshots & Demo Video

Light- and dark-mode dashboard screenshots and a recorded simulator GIF are **unverified / skipped on this build machine** because Playwright and `ffmpeg` are not installed locally (per repository rules, missing tools are never installed silently). Once deployed or run locally at `http://localhost:8000`, all 8 pages (`Dashboard`, `Events`, `DLQ`, `Reconciliation`, `Anomalies`, `Drift`, `Simulator`, `System`) support Light, Dark, and System themes with zero flash on load.

## The Problem

Payment webhook systems routinely face four failure modes that corrupt financial state when handled naively:
1. **Duplicate retries & tampered keys** — network timeouts cause clients to resend identical requests (or reuse keys with different amounts).
2. **Crash mid-processing** — workers die after claiming an event, leaving rows stuck in-flight or double-posting money when recovered.
3. **Floating-point & mutation bugs** — floats introduce rounding drift (`0.1 + 0.2 != 0.3`), and accidental `UPDATE`/`DELETE` silently rewrites accounting history.
4. **Blind settlement mismatches** — bank files arrive late with partial settlements, missing entries, or subtle amount tampering mixed into legitimate noise.

LedgerFlow addresses all four with database-enforced invariants, crash-safe async workers, SQL reconciliation, and an honest, time-split ML anomaly + drift layer.

## Features

- **Idempotent ingestion (`POST /v1/events`)**: Atomic `INSERT ... ON CONFLICT DO NOTHING` + canonical SHA-256 request hashing. Same key + same payload → `200` with `Idempotent-Replay: true`. Same key + different payload → `409 Conflict`. Overload → `503` with `Retry-After`.
- **Crash-safe async worker pool**: PostgreSQL-backed queue using `FOR UPDATE SKIP LOCKED`, bounded `asyncio.Queue` backpressure, lease expiry + reaper, full-jitter exponential backoff, dead-letter queue (`UNIQUE(event_id)` + `replay_count`), and safe idempotent replay.
- **Append-only double-entry ledger**: Every posted payment creates balanced `DEBIT` + `CREDIT` rows stored as integer paise (`BIGINT`). PL/pgSQL triggers block `UPDATE`, `DELETE`, and `TRUNCATE` even for the table owner.
- **Bank settlement reconciliation**: Streaming CSV reader with SHA-256 duplicate-file guard, session-level PostgreSQL advisory lock, chunked inserts (5,000 rows), and single-SQL `FULL OUTER JOIN` matching across `MISSING_IN_LEDGER`, `MISSING_IN_SETTLEMENT`, and `AMOUNT_DIFF` with tolerance cutoff.
- **ML anomaly detection & drift monitoring**: Deterministic `IsolationForest` pipeline with chronological 70/30 time-based split, content-addressed joblib registry with schema guard, 5-seed baseline evaluation (`flag-all`, `diff_ratio > 0.8`), and Population Stability Index (`PSI`) monitoring with `INSUFFICIENT_DATA` guard.
- **Live React dashboard & built-in Simulator**: Light/Dark/System themes, Recharts visualizations, SSE live stream with exponential reconnect and 5s polling fallback, TanStack Table with event timeline drawer, DLQ replay UI with confirm dialogs, drag-and-drop CSV reconciliation, and one-click traffic scenario presets.
- **Operational tooling**: `ledgerflow doctor` live health verification (8 checks), Prometheus `/metrics`, `X-Admin-Key` constant-time protection, `ENABLE_DOCS` toggle, request/CSV size limits, and structured JSON logging with secret redaction.

## Architecture

### Layers & Processes

```mermaid
flowchart TD
    subgraph Interfaces["Three Runtime Processes"]
        API["FastAPI (Process A)\nHTTP + SSE + SPA"]
        Worker["Worker Runner (Process B)\nClaimer + Pool + Reaper"]
        CLI["Typer CLI (Process C)\nreconcile | anomaly | drift | seed | doctor"]
    end
    subgraph Core["Clean Core (Imports Point Inward)"]
        App["Application Use Cases"]
        Domain["Domain (Pure Python)\nMoney | StateMachine | RetryPolicy"]
        Ports["Ports (Protocols)"]
    end
    subgraph Adapters["Adapters"]
        PG["PostgreSQL Adapters\nSQLAlchemy 2.0 Async + asyncpg"]
        CSV["Streaming CSV Reader"]
        ML["IsolationForest + PSI"]
    end
    API --> App
    Worker --> App
    CLI --> App
    App --> Domain
    App --> Ports
    PG -.implements.-> Ports
    CSV -.implements.-> Ports
    ML --> App
    PG --> DB[(PostgreSQL 16)]
```

### Idempotency Sequence (`POST /v1/events`)

```mermaid
sequenceDiagram
    participant C as Client
    participant A as FastAPI
    participant DB as PostgreSQL

    C->>A: POST /v1/events with Idempotency-Key
    A->>A: Validate Pydantic schema and load-shed check
    A->>A: Compute canonical SHA-256 request hash
    A->>DB: BEGIN transaction
    A->>DB: INSERT events ON CONFLICT idempotency_key DO NOTHING RETURNING id
    alt New key (row inserted)
        A->>DB: INSERT idempotency_keys and event_transitions (NULL -> RECEIVED)
        A->>DB: COMMIT
        A-->>C: 202 Accepted (event_id, status RECEIVED)
    else Duplicate key (READ COMMITTED waits for winner)
        A->>DB: SELECT stored request_hash and response from idempotency_keys
        alt Hash matches
            A-->>C: 200 OK with Idempotent-Replay true
        else Hash differs
            A-->>C: 409 Conflict
        end
    end
```

### Worker Flow & Lease Recovery

```mermaid
flowchart LR
    DB[("events: RECEIVED")] -->|"FOR UPDATE SKIP LOCKED CTE"| Claimer["Claimer Task\n(sets locked_by, locked_until, attempts+1)"]
    Claimer -->|"blocking put"| Q["Bounded asyncio.Queue\n(backpressure)"]
    Q --> Pool["Worker Pool\n(semaphore + timeout)"]
    Pool -->|"verify locked_by FOR UPDATE"| Post["Post DEBIT + CREDIT\n-> POSTED"]
    Pool -->|"RetryableError, attempts < max"| Retry["Full-Jitter Backoff\n-> RECEIVED"]
    Pool -->|"PermanentError or max attempts"| DLQ["Upsert DLQ\nUNIQUE(event_id)"]
    Reaper["Lease Reaper"] -->|"locked_until < now"| DB
```

### Database Schema

```mermaid
erDiagram
    events ||--o{ idempotency_keys : "deduplicates"
    events ||--o{ ledger_entries : "posts DEBIT/CREDIT"
    events ||--o{ event_transitions : "timeline"
    events ||--o| dead_letter_events : "DLQ (UNIQUE event_id)"
    reconciliation_runs ||--o{ settlement_records : "streams"
    reconciliation_runs ||--o{ reconciliation_mismatches : "detects"
    reconciliation_mismatches ||--o{ anomaly_scores : "scored by"
    reconciliation_mismatches ||--o{ anomaly_labels : "eval only"
```

## Design Decisions & Trade-Offs

Full records live in [docs/decisions/](docs/decisions/adrs.md) (10 ADRs).

| Trade-Off | Choice | Why | Alternative & Cost |
|---|---|---|---|
| **Queue** | PostgreSQL (`FOR UPDATE SKIP LOCKED`) | Single source of truth; atomic coupling between queue state and double-entry ledger; zero extra broker ops. | **Kafka**: higher ceiling (>10k TPS), durable log replay, but introduces dual-write outbox complexity and heavy infra. |
| **Isolation level** | `READ COMMITTED` | Pairs naturally with `ON CONFLICT DO NOTHING` and row-level `FOR UPDATE` locking without spurious serialization aborts. | **`SERIALIZABLE`**: eliminates all anomalies automatically, but requires retry loops on frequent serialization failures (`40001`). |
| **Worker wakeup** | Short polling with jitter | Simple, stateless, resilient across connection drops and serverless PgBouncer transaction pooling. | **`LISTEN/NOTIFY`**: lower idle latency, but tied to persistent sessions and requires polling fallback anyway to avoid missed notifications. |
| **Lease length** | `LEASE_SECONDS=30` (configurable) | Long enough to avoid false takeovers on brief GC/DB hiccups; short enough that crashed workers recover within ~30–40 s. | Shorter leases speed recovery but increase duplicate work under tail latency; longer leases slow crash recovery. |
| **Money type** | `BIGINT` paise (int only) | Eliminates IEEE-754 float rounding bugs everywhere in DB, Python, and JSON. | `NUMERIC/DECIMAL` works in SQL but easily leaks into floats in JSON/JS clients. |
| **Ledger immutability** | PL/pgSQL triggers (`UPDATE`/`DELETE`/`TRUNCATE`) | Even table-owner connections cannot silently mutate posted money rows. | `REVOKE` alone does not restrict the table owner. |

## Measured Benchmark Results

Copied **verbatim** from [benchmarks/results/m7_suite.md](benchmarks/results/m7_suite.md) (source JSON: [benchmarks/results/m7_suite.json](benchmarks/results/m7_suite.json)). Note: the worker sweep used **300 events/run** (not 20,000) to keep runtime reasonable on a 2-CPU local machine.

- **Date:** 2026-12-27T13:24:35.996363+00:00
- **OS / CPU / RAM:** Windows-11-10.0.26300-SP0 | 2 logical CPUs | 5.89 GB RAM
- **Python:** 3.14.0
- **PostgreSQL:** PostgreSQL 19.0 on x86_64-windows, compiled by msvc-19.44.35230, 64-bit
- **Runs:** 3 per configuration (median, min–max range). Separate API process (`WORKER_EMBEDDED=false`).

### Ingestion API (`POST /v1/events`)
| Concurrency | Req/run | Events/s (median, min–max) | p50 ms | p95 ms | p99 ms | Errors |
|---:|---:|---|---:|---:|---:|---:|
| 1 | 100 | 31.35 (23.36–35.74) | 21.87 | 31.17 | 247.5 | 0 |
| 10 | 300 | 30.85 (27.0–53.58) | 237.58 | 518.72 | 694.78 | 0 |
| 50 | 400 | 42.19 (35.36–45.21) | 996.99 | 2051.77 | 2352.3 | 0 |

### Worker Concurrency Sweep (`batch_size=20`, 300 events/run)
| Concurrency | Events/s (median, min–max) |
|---:|---|
| 1 | 47.71 (6.34–54.45) |
| 2 | 76.21 (74.87–82.3) |
| 4 | 73.89 (72.96–78.12) |
| 8 | 77.53 (75.17–78.88) |
| 16 | 80.17 (78.86–80.86) |

### Worker Batch Size Sweep (`concurrency=8`, 300 events/run)
| Batch Size | Events/s (median, min–max) |
|---:|---|
| 10 | 74.77 (70.69–75.79) |
| 20 | 76.88 (73.86–78.74) |
| 50 | 77.5 (67.83–82.92) |

### Duplicate Storm & Crash Recovery
- **Duplicate storm:** `10000` requests over `500` keys → **`500` events created** in `89.668 s` (`111.52` req/s).
- **Crash recovery:** `40` expired leases reaped → **`40/40` posted**, ledger balanced: **`True`**, recovery time: **`655.91 ms`**.

### Query Plan (`EXPLAIN ANALYZE` on Claim Query)
```text
Limit  (cost=0.27..15.62 rows=20 width=32) (actual time=0.139..0.236 rows=20.00 loops=1)
  Buffers: shared hit=38
  ->  Index Scan using ix_events_claim_ready on events  (cost=0.27..383.87 rows=500 width=32) (actual time=0.137..0.232 rows=20.00 loops=1)
        Index Cond: (next_attempt_at <= '2026-12-27 18:55:35.968625+05:30'::timestamp with time zone)
        Index Searches: 1
        Buffers: shared hit=38
Planning:
  Buffers: shared hit=190
Planning Time: 3.877 ms
Execution Time: 0.333 ms
```

Reproduce on your hardware with `python benchmarks/bench_m7_suite.py` (or `make bench` for the standalone scripts).

## Failure Modes & Mitigations

Full 20-row table with proving test names: [docs/failure-modes.md](docs/failure-modes.md).

| Area | Failure Mode | Protection |
|---|---|---|
| Ingestion | Duplicate retry storm / tampered key | `ON CONFLICT DO NOTHING` + canonical SHA-256 hash (`200` / `409`) |
| Ingestion | Backlog overload | Early load shedding `503` + `Retry-After` |
| Workers | Double claim / queue OOM | `FOR UPDATE SKIP LOCKED` CTE + bounded `asyncio.Queue` |
| Workers | Slow worker post after lease expiry | Ownership re-check `WHERE locked_by = $worker FOR UPDATE` |
| DLQ | Duplicate rows after failed replay | `UNIQUE(event_id)` + upsert + `replay_count` (migration `0009`) |
| Ledger | Mutation, delete, or float drift | `BIGINT` paise + `CHECK (>0)` + PL/pgSQL triggers |
| Recon | Duplicate file / concurrent runs | `UNIQUE(source_name, file_sha256)` + `pg_try_advisory_lock` |
| Security | Unauth writes / DB down / 500 leak | Constant-time `X-Admin-Key`, `/ready` `503`, generic `500` JSON |

## How to Run

### Option 1: Local Development (Python + Node + PostgreSQL)

1. **Create virtual environment & install:**
   ```bash
   python -m venv .venv
   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   # macOS/Linux:        source .venv/bin/activate
   pip install -e ".[dev]"
   ```
2. **Configure environment:**
   ```bash
   cp .env.example .env
   # Edit DATABASE_URL and TEST_DATABASE_URL in .env to match your PostgreSQL instance.
   ```
3. **Create databases** (if they do not exist): `ledgerflow` and `ledgerflow_test`.
4. **Build the frontend** (`web/dist` is git-ignored; `ledgerflow doctor` verifies it exists and FastAPI serves it at `/`):
   ```bash
   cd web && npm ci && npm run build && cd ..
   ```
5. **Migrate, seed, and verify:**
   ```bash
   python -m alembic upgrade head
   ledgerflow seed-demo
   ledgerflow doctor
   ```
6. **Run API & Worker (separate terminals):**
   ```bash
   # Terminal 1 (API):
   python -m uvicorn ledgerflow.interfaces.api.app:create_app --factory --host 127.0.0.1 --port 8000
   # Terminal 2 (Worker):
   ledgerflow worker run
   ```
   *(Single-process shortcut on Windows PowerShell: `$env:WORKER_EMBEDDED="true"; python -m uvicorn ledgerflow.interfaces.api.app:create_app --factory --host 127.0.0.1 --port 8000`)*
7. **Optional frontend hot-reload dev server:**
   ```bash
   cd web && npm run dev   # Vite dev server at http://localhost:5173
   ```

### Option 2: Docker Compose (Pinned `postgres:16-alpine`)

```bash
cp .env.example .env
make up
docker compose exec api ledgerflow seed-demo
# Open http://localhost:8000
```

### Option 3: Cloud Deploy (Render / Railway / Fly.io)

See [DEPLOY.md](DEPLOY.md) for click-by-click setup, [render.yaml](render.yaml), [fly.toml](fly.toml), environment variable reference, and post-deploy checklist.

## How to Test

```bash
ruff check src tests benchmarks
ruff format --check src tests benchmarks
mypy src
pytest --cov=ledgerflow --cov-report=term-missing   # fails below 85% coverage
cd web && npm run lint && npm test && npm run build
ledgerflow doctor
```

## Project Layout

```text
LedgerFlow/
├── Dockerfile, docker-compose.yml, Makefile, render.yaml, fly.toml, DEPLOY.md
├── .github/workflows/ci.yml
├── migrations/versions/          # Alembic async migrations 0001 -> 0009
├── sql/                          # Standalone schema & inspection SQL
├── src/ledgerflow/
│   ├── config.py, container.py
│   ├── domain/                   # Pure Python (enforced by AST test)
│   ├── ports/                    # Protocols (UnitOfWork, Repos, Clock, Processor)
│   ├── application/              # Use cases (ingest, claim, post, reconcile, ml, simulator)
│   ├── adapters/                 # Postgres (SQLAlchemy 2.0 async), CSV, Clock
│   ├── workers/                  # Claimer, bounded pool, reaper, heartbeat
│   ├── ml/                       # Features, IsolationForest, evaluation, PSI, registry
│   ├── generator/                # Seeded synthetic events, anomalies, settlements
│   ├── interfaces/               # FastAPI routers/middleware + Typer CLI
│   └── observability/            # structlog JSON, contextvars, Prometheus metrics
├── web/                          # React 18 + TypeScript + Vite + Tailwind dashboard
├── tests/                        # unit, property, integration, concurrency, fault, ml
├── benchmarks/                   # bench_ingest, bench_workers, bench_m7_suite + results/
└── docs/                         # architecture, failure-modes, interview-notes, resume, decisions/
```

## Honest Limitations

- **Synthetic data only:** Events, accounts, settlements, and anomaly labels are synthetically generated. Offline ML scores represent an **upper bound** on synthetic data, not real-world fraud detection performance.
- **Single PostgreSQL node:** Verified locally on **PostgreSQL 19.0** (`Windows 11`, 2 logical CPUs); Docker Compose and CI are pinned to `postgres:16`. High-availability failover, read replicas, and multi-region sharding are not implemented.
- **Embedded worker on free tiers:** `WORKER_EMBEDDED=true` keeps single-service cloud deploys cheap, but couples API latency and worker CPU. Production should run API and worker as separate processes.
- **Recovery benchmark note:** The M7 crash-recovery benchmark simulates lease expiry via `FakeClock` + `ReapLeases` rather than a live OS `SIGKILL` during sustained load.
- **Unverified tools on this build machine:** `docker`, `playwright`, `lighthouse`, `ffmpeg`, and `pip-audit` are not installed locally, so Docker image build, Lighthouse scores, Playwright screenshots/GIF, and `pip-audit` were **not** executed here.
- **Frontend audit note:** `npm --prefix web audit --audit-level=high` reported 11 advisories (4 moderate, 4 high, 3 critical), all requiring major breaking upgrades (`vite@8`, `vitest@5`, `jsdom@29`, `react-router-dom@7`, `zod@4`). Not auto-upgraded with `--force` to avoid breaking the React 18 / Vite 6 build.

## Future Work

- Transactional **outbox pattern** + **Kafka** consumer groups for >10k TPS horizontal ingestion.
- **Table partitioning** by month on `events`, `event_transitions`, and `ledger_entries`.
- Real bank settlement parsers (**ISO 20022 camt.053**, **MT940**, **NPCI UPI** formats) and SFTP ingestion.
- Analyst feedback loop / active learning for `IsolationForest` threshold tuning and supervised XGBoost comparison.
- OpenTelemetry distributed tracing across API, worker, and database spans.

## License

MIT — see standard MIT license terms.
