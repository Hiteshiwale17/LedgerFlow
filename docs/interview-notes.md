# LedgerFlow Interview Notes

## 30-Second Pitch
"I built LedgerFlow, a full-stack UPI-style payment ingestion and reconciliation engine in Python, FastAPI, PostgreSQL, and React. It guarantees effectively-once double-entry ledger posting using atomic `ON CONFLICT DO NOTHING` idempotency, `FOR UPDATE SKIP LOCKED` async workers with leases and full-jitter DLQ retries, and SQL `FULL OUTER JOIN` bank reconciliation. On top of that, it scores suspicious mismatches with a time-split IsolationForest model, monitors data drift with PSI, and ships with a live React dashboard and traffic simulator."

## Key Interview Questions & Strong Answers

### 1. Why use `ON CONFLICT DO NOTHING` instead of checking if the key exists first?
Check-then-insert has a classic TOCTOU race condition under concurrent retries: two requests both see zero rows and both attempt to insert. `ON CONFLICT DO NOTHING` lets PostgreSQL serialize on the unique index atomically; under `READ COMMITTED`, the second transaction waits until the first commits before returning, so the follow-up `SELECT` reliably reads the winner's committed response and request hash.

### 2. How do you stop a slow worker from double-posting after its lease expired?
When posting to the ledger, the transaction locks the event with `SELECT ... FOR UPDATE WHERE id=$1 AND status='PROCESSING' AND locked_by=$worker_id`. If the reaper already cleared the lease or another worker claimed it, zero rows return and the slow worker aborts silently. As a second safety net, `UNIQUE(event_id, direction)` on `ledger_entries` makes double posting impossible at the database level.

### 3. Why full-jitter exponential backoff instead of fixed exponential backoff?
Plain exponential backoff (`2^attempt`) synchronizes failing clients into waves ("thundering herd") whenever an upstream service recovers. Full jitter spreads retries uniformly over `[0, min(cap, base * 2^attempt)]`, smoothing load and reducing recovery time.

### 4. Why never use `float` for money?
Binary floating-point cannot accurately represent base-10 fractions like `0.10` or `0.20`, leading to penny drift across millions of sums. LedgerFlow stores integer paise in PostgreSQL `BIGINT`, rejects floats/booleans in `Money` and Pydantic (`strict=True`), and formats to INR only in the UI.

### 5. Why use a chronological train/test split for anomaly detection?
In payments, fraud patterns and transaction amounts evolve over time. Random splitting leaks future records into training, overstating offline precision/recall. Chronological 70/30 splitting mirrors production deployment, and the threshold is tuned strictly on the training split.

### 6. Honest Limitations
- Synthetic UPI-style dataset and injected anomalies (real-world fraud needs domain feature stores, merchant graphs, and human review loops).
- PostgreSQL queue is ideal for correctness and simplicity; at extreme throughput (>10k TPS), decoupling ingestion via Kafka or table partitioning would be the next step.
