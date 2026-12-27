-- LedgerFlow Verification & Inspection Queries
-- Run in pgAdmin Query Tool connected to the `ledgerflow` database.

-- 1. List all tables in public schema
SELECT tablename
FROM pg_tables
WHERE schemaname = 'public'
ORDER BY tablename;

-- 2. Event counts by lifecycle status
SELECT status, COUNT(*) AS count
FROM events
GROUP BY status
ORDER BY status;

-- 3. Verify double-entry ledger balance (DEBIT must equal CREDIT)
SELECT
    direction,
    COUNT(*) AS entries,
    SUM(amount_minor) AS total_paise,
    ROUND(SUM(amount_minor) / 100.0, 2) AS total_inr
FROM ledger_entries
GROUP BY direction;

-- 4. Latency percentiles (ms)
SELECT
    ROUND(percentile_cont(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000)::numeric, 2) AS p50_ms,
    ROUND(percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000)::numeric, 2) AS p95_ms,
    ROUND(percentile_cont(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000)::numeric, 2) AS p99_ms
FROM events
WHERE processed_at IS NOT NULL;

-- 5. Reconciliation mismatches & ML anomaly flags
SELECT
    m.mismatch_type,
    COUNT(*) AS total,
    COUNT(*) FILTER (WHERE s.is_anomaly) AS flagged_anomalies
FROM reconciliation_mismatches m
LEFT JOIN anomaly_scores s ON s.mismatch_id = m.id
GROUP BY m.mismatch_type;

-- 6. Dead-letter queue (latest 20)
SELECT event_id, attempts, replay_result, LEFT(error, 80) AS error_preview, failed_at
FROM dead_letter_events
ORDER BY failed_at DESC
LIMIT 20;

-- 7. Latest PSI drift reports
SELECT feature, ROUND(psi::numeric, 4) AS psi, status, created_at
FROM drift_reports
ORDER BY created_at DESC
LIMIT 15;

-- 8. Full state transition timeline for the most recent event
SELECT from_status, to_status, reason, worker_id, at
FROM event_transitions
WHERE event_id = (SELECT id FROM events ORDER BY received_at DESC LIMIT 1)
ORDER BY at ASC;

-- 9. Worker heartbeats
SELECT worker_id, pid, processed_count, last_seen
FROM worker_heartbeats
ORDER BY last_seen DESC;

-- 10. Optional: Prove append-only trigger works (uncomment to test — MUST raise exception!)
-- UPDATE ledger_entries SET amount_minor = 1 WHERE id = 1;
