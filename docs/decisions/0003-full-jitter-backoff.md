# ADR 0003: Full-Jitter Exponential Backoff

- **Status:** Accepted
- **Context:** When an upstream bank recovers from an outage, synchronized exponential retries cause thundering-herd spikes.
- **Decision:** Sample retry delay uniformly from `[0, min(cap, base * 2^attempt)]` with an injectable `random.Random` and overflow guard (`attempt >= 1000` returns `cap`).
- **Consequences:** Smooths retry traffic over time and keeps unit/property tests deterministic.
