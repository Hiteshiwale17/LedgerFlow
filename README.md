# LedgerFlow

> High-throughput UPI-style payment event ingestion, append-only double-entry ledger, bank settlement reconciliation engine, IsolationForest anomaly detector, PSI drift monitor, and real-time React dashboard.

![CI](https://img.shields.io/badge/CI-pytest%20%7C%20mypy%20%7C%20ruff%20%7C%20vitest-4F46E5)
![Python](https://img.shields.io/badge/Python-3.11%2B-0284C7)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15%2B-0D9488)
![React](https://img.shields.io/badge/React-18%20%2B%20TypeScript-64748B)

## Features

- **Idempotent ingestion (`POST /v1/events`)**: Atomic `INSERT ... ON CONFLICT DO NOTHING` + canonical SHA-256 request hashing. Same key + same payload → `200` with `Idempotent-Replay: true`. Same key + different payload → `409 Conflict`. Overload → `503` with `Retry-After`.
- **Crash-safe async worker pool**: PostgreSQL-backed queue using `FOR UPDATE SKIP LOCKED`, bounded `asyncio.Queue` backpressure, lease expiry + reaper, full-jitter exponential backoff, dead-letter queue (DLQ), and safe idempotent replay.
- **Append-only double-entry ledger**: Every posted payment creates balanced `DEBIT` + `CREDIT` rows stored as integer paise (`BIGINT`). A PostgreSQL trigger blocks `UPDATE`, `DELETE`, and `TRUNCATE`.
- **Bank settlement reconciliation**: Streaming CSV reader with SHA-256 duplicate-file guard, session-level PostgreSQL advisory lock, and single-SQL `FULL OUTER JOIN` matching across 3 mismatch types (`MISSING_IN_LEDGER`, `MISSING_IN_SETTLEMENT`, `AMOUNT_DIFF`) with tolerance window.
- **ML anomaly detection & drift monitoring**: Deterministic `IsolationForest` pipeline with chronological 70/30 time-based split, content-addressed model registry, and Population Stability Index (`PSI`) monitoring with `STABLE` / `WARNING` / `DRIFT` thresholds.
- **Live React dashboard & built-in Simulator**: Light/Dark/System themes, Recharts visualizations, SSE live stream with reconnect fallback, TanStack Table with event timeline drawer, DLQ replay UI, CSV drag-and-drop reconciliation, and one-click traffic scenario presets.

## Architecture

```mermaid
flowchart TD
    subgraph Interfaces
        API["FastAPI (Process A)\nHTTP + SSE + SPA"]
        Worker["Worker Runner (Process B)\nClaimer + Pool + Reaper"]
        CLI["Typer CLI (Process C)\nreconcile | anomaly | drift | seed"]
    end
    subgraph Core
        App["Application Use Cases"]
        Domain["Domain (Pure Python)\nMoney | StateMachine | RetryPolicy"]
        Ports["Ports (Protocols)"]
    end
    subgraph Adapters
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
    PG --> DB[(PostgreSQL 15+)]
```

### Database Schema

```mermaid
erDiagram
    events ||--o{ idempotency_keys : "deduplicates"
    events ||--o{ ledger_entries : "posts DEBIT/CREDIT"
    events ||--o{ event_transitions : "timeline"
    events ||--o{ dead_letter_events : "DLQ"
    reconciliation_runs ||--o{ settlement_records : "streams"
    reconciliation_runs ||--o{ reconciliation_mismatches : "detects"
    reconciliation_mismatches ||--o{ anomaly_scores : "scored by"
```

## Quick Start

### Option 1: Docker Compose (Recommended)
```bash
cp .env.example .env
make up
# Open http://localhost:8000
docker compose exec api ledgerflow seed-demo
```

### Option 2: Local Development
```bash
# Backend
pip install -e ".[dev]"
alembic upgrade head
ledgerflow seed-demo
make api-dev      # Terminal 1: http://localhost:8000
make worker       # Terminal 2: standalone worker process

# Frontend
cd web && npm install && npm run dev   # Terminal 3: http://localhost:5173
```

## Cloud Deployment Recipes

### Render / Railway (Single Service + Managed PostgreSQL)
1. Provision a managed **PostgreSQL 15+** instance.
2. Create a Web Service from this repo's `Dockerfile`.
3. Set environment variables:
   - `DATABASE_URL` = your managed Postgres URL (`postgres://...` is auto-converted to `postgresql+asyncpg://...`)
   - `WORKER_EMBEDDED=true`
   - `ADMIN_KEY=<strong-random-secret>`
   - `ENVIRONMENT=production`
   - `SIMULATOR_MAX_RATE=100`
   - `SIMULATOR_MAX_SECONDS=120`
   - `CORS_ORIGINS=https://your-app-domain.com`
4. Run one-time seeding in the service shell:
   ```bash
   ledgerflow seed-demo
   ```

### Fly.io (App + Worker Process Groups)
- Deploy the Docker image with `api` and `worker` process groups (`ledgerflow worker run`), attach Fly Postgres, and set `WORKER_EMBEDDED=false`.

## Testing

```bash
ruff check src tests
mypy src
pytest --cov=ledgerflow --cov-report=term-missing
cd web && npm run lint && npm test && npm run build
```

## Measured Local Benchmark Results

> Captured directly from `benchmarks/results/` (rough local run, PostgreSQL 19 on Windows 11, Python 3.14.0):

| Benchmark | Requests / Count | Concurrency | Wall Time | Throughput | p50 / p95 / p99 |
|---|---:|---:|---:|---:|---|
| Ingestion API (`bench_ingest.py`) | 500 (`202`: 500) | 20 | 9.948 s | **50.26 events/s** | 298.63 / 593.33 / 1626.37 ms |
| End-to-end workers (`bench_workers.py`) | 1,000 | 8 (batch 20) | 14.564 s | **68.66 events/s** | — |

### Synthetic ML Evaluation (`seed-demo`, chronological 70/30 split)
- Model: `iforest-6eb4b31bc2` (train: 420 rows / 40 anomalies, test: 180 rows / 16 anomalies, threshold: `0.42`)
- **Precision:** `0.8889` | **Recall:** `1.0000` | **F1:** `0.9412` | **PR-AUC:** `1.0000` (`TN=162, FP=2, FN=0, TP=16`)

Run `make bench` against your own environment to reproduce both `bench_ingest.py` and `bench_workers.py`.

## Design Trade-Offs

| Decision | Choice | Why |
|---|---|---|
| Queue | PostgreSQL (`FOR UPDATE SKIP LOCKED`) | Single source of truth, ACID with ledger, zero extra infra |
| Money | `BIGINT` paise (int only) | Eliminates IEEE-754 floating-point rounding bugs |
| Ledger immutability | PL/pgSQL trigger | Blocks `UPDATE`/`DELETE`/`TRUNCATE` even for table owner |
| Live updates | Server-Sent Events (SSE) | Unidirectional fan-out, auto-reconnect, works cleanly over HTTP |
| ML split | Chronological 70/30 | Prevents future data leakage in time-ordered payment streams |

## Limitations & Future Work
- Synthetic UPI-style data only; real production systems require PCI-DSS controls, bank SFTP/ISO-20022 formats, and Kafka/partitioned queues at >10k TPS.
- See [docs/architecture.md](docs/architecture.md), [docs/failure-modes.md](docs/failure-modes.md), and [docs/interview-notes.md](docs/interview-notes.md).
