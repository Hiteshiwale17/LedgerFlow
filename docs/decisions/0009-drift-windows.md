# ADR 0009: 12h/24h Drift Windows and `INSUFFICIENT_DATA`

- **Status:** Accepted
- **Context:** Short windows (e.g., 15m) often contain too few events or only a single hour of traffic, producing noisy or meaningless PSI scores.
- **Decision:** Default `CheckDrift` to comparing equal 12h baseline vs 12h current windows (24h total) with `MIN_DRIFT_SAMPLES = 30` (`10` minute buckets for `events_per_minute`). When either window is below minimum, store `psi = NULL` and `status = 'INSUFFICIENT_DATA'` instead of fabricating `0.0`.
- **Consequences:** Prevents false alarms during quiet periods or right after deployment.
