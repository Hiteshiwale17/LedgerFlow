# ADR 0010: `UNIQUE(event_id)` and `replay_count` on Dead-Letter Queue

- **Status:** Accepted
- **Context:** Earlier code called `record_replay_outcome()` and then unconditionally called `dlq.insert()` whenever a replayed event failed again. Replaying 31 blocked events created 62 rows in `dead_letter_events` (exact duplicates for the same `event_id`).
- **Decision:** Migration `0009` deduplicates existing rows keeping the newest per `event_id`, adds `replay_count INT NOT NULL DEFAULT 0`, and enforces `UNIQUE(event_id)`. `PostgresDLQRepo.insert()` upserts on conflict, and `mark_replayed()` increments `replay_count`.
- **Consequences:** Strictly one DLQ row per event enforced by PostgreSQL, even after repeated failed replays.
