# Architecture Decision Records (Index)

Individual ADRs are maintained in this folder:

1. [0001-postgres-as-queue.md](0001-postgres-as-queue.md) — PostgreSQL as Queue (`FOR UPDATE SKIP LOCKED`)
2. [0002-lease-and-reaper.md](0002-lease-and-reaper.md) — Worker Leases and Reaper Recovery
3. [0003-full-jitter-backoff.md](0003-full-jitter-backoff.md) — Full-Jitter Exponential Backoff
4. [0004-trigger-append-only-ledger.md](0004-trigger-append-only-ledger.md) — Trigger-Based Append-Only Ledger
5. [0005-money-as-paise.md](0005-money-as-paise.md) — Money as Integer Paise (`BIGINT`)
6. [0006-sse-over-websocket.md](0006-sse-over-websocket.md) — Server-Sent Events (SSE) over WebSocket
7. [0007-isolation-forest.md](0007-isolation-forest.md) — IsolationForest for Mismatch Anomaly Scoring
8. [0008-time-based-split.md](0008-time-based-split.md) — Chronological Time-Based Split
9. [0009-drift-windows.md](0009-drift-windows.md) — 24h vs 24h Drift Windows and Minimum Sample Guard
10. [0010-dlq-unique-event-id.md](0010-dlq-unique-event-id.md) — `UNIQUE(event_id)` on `dead_letter_events` and `replay_count`
