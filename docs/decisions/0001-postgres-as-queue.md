# ADR 0001: PostgreSQL as Queue (`FOR UPDATE SKIP LOCKED`)

- **Status:** Accepted
- **Context:** LedgerFlow needs durable, crash-safe event delivery between API ingestion and background workers without introducing a separate broker like Kafka or RabbitMQ for a single-deploy project.
- **Decision:** Use PostgreSQL's `events` table as the durable queue via a CTE with `FOR UPDATE SKIP LOCKED`, feeding a bounded in-memory `asyncio.Queue` for backpressure.
- **Consequences:**
  - *Good:* Atomic coupling between event status and double-entry ledger writes; zero dual-write bugs; one database to back up and deploy.
  - *Trade-off:* Lower throughput ceiling than partitioned Kafka topics (>10k TPS). Acceptable for reconciliation-scale workloads.
