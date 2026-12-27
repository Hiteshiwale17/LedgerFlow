# LedgerFlow — Resume & Portfolio Pack

## Project Description (3 lines)
Built **LedgerFlow**, a deployable UPI-style payment ingestion, double-entry ledger, and reconciliation engine using Python (FastAPI, SQLAlchemy 2.0 async, PostgreSQL), scikit-learn, and React/TypeScript. Implements atomic idempotency, crash-safe `SKIP LOCKED` async workers with leases and DLQ replay, SQL reconciliation, IsolationForest anomaly detection, PSI drift monitoring, and a live SSE dashboard with a built-in traffic simulator. Verified end-to-end with unit, property, concurrency, fault-injection, and benchmark suites.

## Resume Bullets (using ONLY numbers from `benchmarks/results/`)
- Benchmarked HTTP payment ingestion (`POST /v1/events`) as a separate API process (`WORKER_EMBEDDED=false`), measuring **31.35 events/s** median at concurrency 1 (p50 `21.87 ms`, p95 `31.17 ms`), **30.85 events/s** at concurrency 10 (p50 `237.58 ms`, p95 `518.72 ms`), and **42.19 events/s** at concurrency 50 (range `35.36–45.21`, `0` errors across 3 runs) *(source: `benchmarks/results/m7_suite.json`)*.
- Swept PostgreSQL `FOR UPDATE SKIP LOCKED` worker throughput across concurrency `{1, 2, 4, 8, 16}` (`batch_size=20`, 300 events/run), scaling from **47.71 events/s** at concurrency 1 to **76.21 events/s** at concurrency 2 and plateauing at **80.17 events/s** at concurrency 16 on a 2-CPU host *(source: `benchmarks/results/m7_suite.json`)*.
- Stress-tested atomic `ON CONFLICT DO NOTHING` idempotency with a **10,000-request duplicate storm** across **500** keys, producing strictly **500** events in **89.668 s** (**111.52 req/s**) with zero duplicates *(source: `benchmarks/results/m7_suite.json`)*.
- Verified lease-expiry crash recovery by reaping **40** expired leases into a balanced double-entry ledger (**40/40** posted, `ledger_balanced: true`) in **655.91 ms**, backed by an append-only PL/pgSQL trigger and partial index claim plan executing in **0.333 ms** (`EXPLAIN ANALYZE`, `ix_events_claim_ready`) *(source: `benchmarks/results/m7_suite.json`)*.
- Swept worker `batch_size` `{10, 20, 50}` at concurrency 8 (300 events/run), measuring **74.77**, **76.88**, and **77.5 events/s** medians respectively, confirming DB commit round-trips rather than batch size dominate throughput on 2 logical CPUs *(source: `benchmarks/results/m7_suite.json`)*.

> **Note:** Every metric above was measured on 2026-12-27 on Windows 11 (2 logical CPUs, 5.89 GB RAM, Python 3.14.0, PostgreSQL 19.0). See [benchmarks/results/m7_suite.md](../benchmarks/results/m7_suite.md) for full tables and min–max ranges.

## LinkedIn Post Draft

> I built **LedgerFlow**, an end-to-end UPI-style payment ingestion and reconciliation engine designed around the real failure modes of fintech backends: duplicate retries, crashed workers, floating-point drift, and silent settlement mismatches.
>
> Key engineering highlights:
> - **Effectively-once ingestion** using PostgreSQL `INSERT ... ON CONFLICT DO NOTHING` + canonical SHA-256 request hashing (verified under a **10,000-request duplicate storm** over 500 keys → exactly **500** events created)
> - **Crash-safe async worker pool** with `FOR UPDATE SKIP LOCKED` (claim query `EXPLAIN ANALYZE`: **0.333 ms** on a partial index), bounded queue backpressure, lease expiry + reaper (**40/40** recovered into a balanced ledger in **655.91 ms**), full-jitter retries, and `UNIQUE(event_id)` DLQ replay
> - **Append-only double-entry ledger** in integer paise (`BIGINT`) protected by PL/pgSQL triggers blocking `UPDATE`, `DELETE`, and `TRUNCATE`
> - **Streaming CSV reconciliation**, time-split **IsolationForest** anomaly detection evaluated against baselines across multiple seeds, **PSI** drift monitoring, and a live **React 18 + TypeScript** dashboard with SSE updates and a traffic simulator
>
> Benchmarks were run locally (3 runs each, reporting honest medians and ranges on a 2-CPU Windows machine, PostgreSQL 19) and all limitations — including synthetic data and single-node Postgres — are documented openly in the README.
>
> Feedback and code reviews welcome! [Repo link]
>
> #Python #PostgreSQL #FastAPI #SystemDesign #DataScience #MLEngineering #React #Fintech
