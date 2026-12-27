# LedgerFlow M7 Benchmark Results

- **Date:** 2026-12-27T13:24:35.996363+00:00
- **OS / CPU / RAM:** Windows-11-10.0.26300-SP0 | 2 logical CPUs | 5.89 GB RAM
- **Python:** 3.14.0
- **PostgreSQL:** PostgreSQL 19.0 on x86_64-windows, compiled by msvc-19.44.35230, 64-bit
- **Runs:** 3 per configuration (median, min–max range). Separate API process (`WORKER_EMBEDDED=false`).

## Ingestion API (`POST /v1/events`)
| Concurrency | Req/run | Events/s (median, min–max) | p50 ms | p95 ms | p99 ms | Errors |
|---:|---:|---|---:|---:|---:|---:|
| 1 | 100 | 31.35 (23.36–35.74) | 21.87 | 31.17 | 247.5 | 0 |
| 10 | 300 | 30.85 (27.0–53.58) | 237.58 | 518.72 | 694.78 | 0 |
| 50 | 400 | 42.19 (35.36–45.21) | 996.99 | 2051.77 | 2352.3 | 0 |

## Worker Concurrency Sweep (`batch_size=20`, 300 events/run)
| Concurrency | Events/s (median, min–max) |
|---:|---|
| 1 | 47.71 (6.34–54.45) |
| 2 | 76.21 (74.87–82.3) |
| 4 | 73.89 (72.96–78.12) |
| 8 | 77.53 (75.17–78.88) |
| 16 | 80.17 (78.86–80.86) |

## Worker Batch Size Sweep (`concurrency=8`, 300 events/run)
| Batch Size | Events/s (median, min–max) |
|---:|---|
| 10 | 74.77 (70.69–75.79) |
| 20 | 76.88 (73.86–78.74) |
| 50 | 77.5 (67.83–82.92) |

## Duplicate Storm & Crash Recovery
- **Duplicate storm:** `10000` requests over `500` keys → **`500` events created** in `89.668 s` (`111.52` req/s).
- **Crash recovery:** `40` expired leases reaped → **`40/40` posted**, ledger balanced: **`True`**, recovery time: **`655.91 ms`**.

## Query Plan (`EXPLAIN ANALYZE` on Claim Query)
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
