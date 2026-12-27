# ADR 0002: Worker Leases and Periodic Reaper

- **Status:** Accepted
- **Context:** A worker can crash, get OOM-killed, or stall mid-event after claiming a row.
- **Decision:** Claimed rows store `locked_by` and `locked_until`. A periodic reaper returns expired `PROCESSING` rows (`locked_until < now()`) back to `RECEIVED`. Posting locks the row `FOR UPDATE WHERE status='PROCESSING' AND locked_by=$worker_id` and aborts if 0 rows match.
- **Consequences:** Prevents stuck `PROCESSING` rows and prevents slow zombies from overwriting recovered results.
