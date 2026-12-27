# Architecture Decision Records (ADRs)

## ADR 0001: PostgreSQL as Queue (`FOR UPDATE SKIP LOCKED`)
- **Decision**: Use PostgreSQL as both queue and ledger instead of introducing Kafka/RabbitMQ.
- **Why**: Guarantees atomic coupling between event status and ledger posting, eliminates dual-write issues, and simplifies single-command local and free-tier cloud deploys.
- **Trade-off**: Lower ceiling than Kafka at extreme TPS (>10k/s), but clean and ACID for payment reconciliation workloads.

## ADR 0002: Integer Paise (`BIGINT`) for Money
- **Decision**: Represent all monetary amounts as integer minor units (paise) in DB, Python, and JSON.
- **Why**: IEEE-754 floats introduce rounding errors (e.g., `0.1 + 0.2 != 0.3`). Formatting to `₹1,23,450.50` happens strictly at display time.

## ADR 0003: Trigger-Based Append-Only Ledger
- **Decision**: Enforce immutability via PL/pgSQL triggers on `UPDATE`, `DELETE`, and `TRUNCATE`.
- **Why**: `REVOKE` permissions do not restrict the table owner; triggers guarantee even admin connections cannot silently mutate posted money entries.

## ADR 0004: Lease + Reaper for Crash Recovery
- **Decision**: Claimed events carry `locked_by` and `locked_until`. A periodic reaper reclaims expired leases.
- **Why**: Prevents permanently stuck `PROCESSING` rows when workers crash mid-flight, and final ownership check prevents slow workers from overwriting recovered results.

## ADR 0005: Full-Jitter Exponential Backoff
- **Decision**: Retry delay sampled uniformly from `[0, min(cap, base * 2**attempt)]`.
- **Why**: Eliminates thundering-herd retry spikes when an upstream bank recovers from an outage.

## ADR 0006: Server-Sent Events (SSE) over WebSocket
- **Decision**: Use SSE with a single shared broadcaster task for live dashboard updates.
- **Why**: Dashboard traffic is unidirectional (server → browser); SSE supports automatic browser reconnection, works cleanly over standard HTTP/proxies, and avoids per-client DB polling.

## ADR 0007: IsolationForest for Unsupervised Mismatch Anomaly Scoring
- **Decision**: Use scaled `IsolationForest(n_estimators=200, random_state=42)` producing normalized `[0, 1]` scores.
- **Why**: Real-world payment mismatches are heavily imbalanced and mostly unlabelled; IsolationForest isolates high-ratio diffs, bursts, and odd-hour anomalies effectively with deterministic seeds.

## ADR 0008: Strict Chronological Time-Based Split
- **Decision**: Train on oldest 70% of mismatches by timestamp, evaluate on newest 30%.
- **Why**: Random splits leak future patterns into training and inflate precision/recall unrealistically for financial time-series data.
