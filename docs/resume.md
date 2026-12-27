# LedgerFlow — Resume & Portfolio Pack

## Project Description (3 lines)
Built **LedgerFlow**, a deployable UPI-style payment ingestion, double-entry ledger, and reconciliation platform using Python (FastAPI, SQLAlchemy 2.0 async, PostgreSQL), scikit-learn, and React/TypeScript. Features atomic idempotency, crash-safe `SKIP LOCKED` async workers with leases and DLQ replay, SQL reconciliation, IsolationForest anomaly detection, PSI drift monitoring, and a live SSE dashboard with a built-in traffic simulator.

## Resume Bullets (backed by measured results in `benchmarks/results/`)
- Benchmarked **50.26 events/s** sustained HTTP ingestion (`500/500` `202 Accepted` at concurrency 20, p50 `298.63 ms` / p95 `593.33 ms`) and **68.66 events/s** end-to-end worker throughput (`1,000` events in `14.564 s`, `worker_concurrency=8`, `claim_batch_size=20`) locally on PostgreSQL 19 with **86.92%** backend coverage (`60/60` tests passing).
- Evaluated `IsolationForest` on a chronological 70/30 split of synthetic labelled payment mismatches (`iforest-6eb4b31bc2`, test `n=180`), achieving **88.89% precision**, **100% recall**, and **0.9412 F1** (`PR-AUC=1.0000`).
- Engineered an idempotent payment ingestion API in FastAPI + PostgreSQL using `ON CONFLICT DO NOTHING` and canonical SHA-256 hashing, preventing duplicate event creation across 50 concurrent identical requests and rejecting payload tampering with `409 Conflict`.
- Built a crash-safe async worker pool using `FOR UPDATE SKIP LOCKED`, bounded `asyncio.Queue` backpressure, lease expiry/reaper recovery, full-jitter exponential backoff, and DLQ replay, enforcing balanced double-entry accounting via `BIGINT` paise and append-only PL/pgSQL triggers.
- Implemented streaming bank settlement reconciliation with SHA-256 duplicate-file guards, PostgreSQL advisory locks, and single-query `FULL OUTER JOIN` mismatch detection across `MISSING_IN_LEDGER`, `MISSING_IN_SETTLEMENT`, and `AMOUNT_DIFF` categories.
- Added an `IsolationForest` anomaly scoring layer (chronological 70/30 split, content-addressed joblib registry) and Population Stability Index (`PSI`) drift monitoring exposed via CLI and REST APIs.
- Designed a responsive React 18 + TypeScript dashboard (Light/Dark themes, Recharts, TanStack Query/Table, SSE live stream) with an interactive traffic simulator for real-time end-to-end verification.
