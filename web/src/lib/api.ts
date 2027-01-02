import { z } from "zod";
import { useUiStore } from "@/store/uiStore";

export const OverviewSchema = z.object({
  ingested: z.number(),
  posted: z.number(),
  queued: z.number(),
  in_flight: z.number(),
  dlq: z.number(),
  retries: z.number(),
  duplicates_served: z.number(),
  error_rate: z.number(),
  p50_ms: z.number(),
  p95_ms: z.number(),
  p99_ms: z.number(),
  throughput_per_sec: z.number(),
  active_workers: z.number(),
  ledger_debit_minor: z.number(),
  ledger_credit_minor: z.number(),
  ledger_balanced: z.boolean(),
  ts: z.string(),
});
export type Overview = z.infer<typeof OverviewSchema>;

export const TimeseriesPointSchema = z.object({
  ts: z.string(),
  ingested: z.number(),
  posted: z.number(),
  ingest_rate: z.number(),
  throughput: z.number(),
  retried: z.number(),
  dlq: z.number(),
  queue_depth: z.number(),
  p50_ms: z.number(),
  p95_ms: z.number(),
  p99_ms: z.number(),
  duplicates_served: z.number(),
});
export type TimeseriesPoint = z.infer<typeof TimeseriesPointSchema>;

export const EventItemSchema = z.object({
  id: z.string(),
  idempotency_key: z.string(),
  event_type: z.enum(["PAYMENT", "REFUND", "REVERSAL"]),
  payer_account: z.string(),
  payee_account: z.string(),
  amount_minor: z.number(),
  currency: z.string(),
  payload: z.record(z.unknown()),
  status: z.enum(["RECEIVED", "PROCESSING", "POSTED", "DLQ"]),
  attempts: z.number(),
  next_attempt_at: z.string(),
  last_error: z.string().nullable(),
  locked_by: z.string().nullable(),
  locked_until: z.string().nullable(),
  version: z.number(),
  received_at: z.string(),
  processed_at: z.string().nullable(),
  latency_ms: z.number().nullable(),
});
export type EventItem = z.infer<typeof EventItemSchema>;

export interface EventDetail {
  event: EventItem;
  transitions: Array<{
    id: number;
    from_status: string | null;
    to_status: string;
    reason: string | null;
    worker_id: string | null;
    at: string;
  }>;
  ledger_entries: Array<{
    id: number;
    account: string;
    direction: "DEBIT" | "CREDIT";
    amount_minor: number;
    currency: string;
    created_at: string;
  }>;
}

export interface DLQItem {
  id: number;
  event_id: string;
  error: string;
  attempts: number;
  failed_at: string;
  replayed_at: string | null;
  replay_result: "SUCCESS" | "FAILED" | null;
  replay_count: number;
}

export interface ReconRun {
  id: string;
  source_name: string;
  file_sha256: string;
  as_of: string;
  started_at: string;
  finished_at: string | null;
  status: "RUNNING" | "COMPLETED" | "FAILED";
  total_matched: number;
  total_mismatch: number;
  by_type?: Record<string, number>;
}

export interface MismatchItem {
  id: number;
  run_id: string;
  event_id: string | null;
  external_ref: string | null;
  mismatch_type: "MISSING_IN_LEDGER" | "MISSING_IN_SETTLEMENT" | "AMOUNT_DIFF";
  ledger_amount: number | null;
  settled_amount: number | null;
  detected_at: string;
  anomaly_score: number | null;
  is_anomaly: boolean | null;
}

export interface BaselineMetrics {
  name: string;
  precision: number;
  recall: number;
  f1: number;
  pr_auc: number;
  confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
}

export interface AnomalyMultiSeedSummary {
  seeds: number[];
  samples_per_seed: number;
  total_test_size: number;
  total_test_positives: number;
  summary: Record<
    string,
    {
      precision: { mean: number; std: number };
      recall: { mean: number; std: number };
      f1: { mean: number; std: number };
      pr_auc: { mean: number; std: number };
    }
  >;
}

export interface AnomalySummary {
  model_version: string | null;
  threshold: number | null;
  metrics: {
    precision?: number;
    recall?: number;
    f1?: number;
    pr_auc?: number;
    train_size?: number;
    test_size?: number;
    train_positive_count?: number;
    test_positive_count?: number;
    confusion_matrix?: { tn: number; fp: number; fn: number; tp: number };
    baselines?: Record<string, BaselineMetrics>;
    multi_seed?: AnomalyMultiSeedSummary;
  };
  sklearn_version: string | null;
  total_scored: number;
  anomaly_count: number;
  items: Array<{
    id: number;
    mismatch_id: number;
    model_version: string;
    score: number;
    is_anomaly: boolean;
    scored_at: string;
    run_id: string;
    event_id: string | null;
    external_ref: string | null;
    mismatch_type: string;
    ledger_amount: number | null;
    settled_amount: number | null;
    abs_diff: number;
    diff_ratio: number;
    payer_account: string | null;
  }>;
  histogram: Array<{ bin: string; start: number; count: number }>;
  scatter: Array<{
    mismatch_id: number;
    diff_ratio: number;
    score: number;
    is_anomaly: boolean;
    mismatch_type: string;
  }>;
}

export interface DriftReport {
  id: number;
  feature: string;
  psi: number | null;
  status: "STABLE" | "WARNING" | "DRIFT" | "INSUFFICIENT_DATA";
  window_start: string;
  window_end: string;
  created_at: string;
  baseline_hist: number[];
  current_hist: number[];
  bin_edges: number[];
}

export interface SimulatorStatus {
  running: boolean;
  paused: boolean;
  sent: number;
  created: number;
  duplicates_sent: number;
  duplicates_blocked: number;
  rejected: number;
  shed: number;
  elapsed_seconds: number;
  target_rate?: number;
  actual_rate?: number;
  max_rate: number;
  max_seconds: number;
  config: {
    rate: number;
    duration_seconds: number;
    duplicate_rate: number;
    bad_data_rate: number;
    retryable_failure_rate: number;
    permanent_failure_rate: number;
    burst_mode: boolean;
    anomaly_rate: number;
    drift_shift: boolean;
    seed: number;
    scenario: string | null;
  };
  scenarios: Array<{
    name: string;
    title: string;
    description: string;
    rate: number;
    duration_seconds: number;
    duplicate_rate: number;
    bad_data_rate: number;
    retryable_failure_rate: number;
    permanent_failure_rate: number;
    burst_mode: boolean;
    anomaly_rate: number;
    drift_shift: boolean;
  }>;
}

export interface SystemInfo {
  version: string;
  environment: string;
  migration_version: string;
  admin_key_required: boolean;
  worker_embedded: boolean;
  config: Record<string, string | number | boolean>;
  workers: Array<{
    worker_id: string;
    started_at: string;
    last_seen: string;
    processed_count: number;
    pid: number;
    alive: boolean;
  }>;
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const adminKey = useUiStore.getState().adminKey;
  const headers = new Headers(init.headers);
  if (adminKey) headers.set("X-Admin-Key", adminKey);
  if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let msg = res.statusText || "Request failed";
    try {
      const body = (await res.json()) as {
        error?: { code?: string; message?: string };
        detail?: string;
      };
      if (body.error?.message) {
        code = body.error.code || code;
        msg = body.error.message;
      } else if (body.detail) {
        msg = body.detail;
      }
    } catch {
      // ignore json parse errors
    }
    throw new ApiError(res.status, code, msg);
  }
  return (await res.json()) as T;
}

export const api = {
  getOverview: async () => OverviewSchema.parse(await request<unknown>("/v1/stats/overview")),
  getTimeseries: async (window: "15m" | "1h" | "24h") => {
    const raw = await request<{ window: string; points: unknown[] }>(
      `/v1/stats/timeseries?window=${window}`,
    );
    return {
      window: raw.window,
      points: z.array(TimeseriesPointSchema).parse(raw.points),
    };
  },
  listEvents: (params: URLSearchParams) =>
    request<{ items: EventItem[]; next_cursor: string | null; has_more: boolean }>(
      `/v1/events?${params.toString()}`,
    ),
  getEventDetail: (id: string) => request<EventDetail>(`/v1/events/${id}`),
  listDlq: (onlyUnreplayed = false) =>
    request<{ total: number; items: DLQItem[] }>(
      `/v1/dlq?limit=200&only_unreplayed=${onlyUnreplayed}`,
    ),
  replayDlq: (payload: { event_ids?: string[]; replay_all?: boolean }) =>
    request<{ replayed_count: number; event_ids: string[] }>("/v1/dlq/replay", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listReconRuns: () => request<{ items: ReconRun[] }>("/v1/reconciliation/runs"),
  getReconRun: (id: string) => request<ReconRun>(`/v1/reconciliation/runs/${id}`),
  getReconMismatches: (id: string, type?: string) => {
    const qs = type ? `?mismatch_type=${type}&limit=200` : "?limit=200";
    return request<{ items: MismatchItem[] }>(`/v1/reconciliation/runs/${id}/mismatches${qs}`);
  },
  uploadSettlement: (file: File, toleranceHours = 0) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{
      run: ReconRun;
      bad_rows_count: number;
      bad_rows: Array<{ line_number: number; reason: string; raw: string }>;
    }>(`/v1/reconciliation/runs?tolerance_hours=${toleranceHours}`, {
      method: "POST",
      body: fd,
    });
  },
  getAnomalies: (onlyAnomalies = false) =>
    request<AnomalySummary>(`/v1/anomalies?only_anomalies=${onlyAnomalies}&limit=200`),
  scoreAnomalies: (retrain = false) =>
    request<{
      scored_count: number;
      anomalies_found: number;
      model_version: string;
      metrics: Record<string, unknown>;
    }>("/v1/anomalies/score", {
      method: "POST",
      body: JSON.stringify({ retrain }),
    }),
  getDrift: () => request<{ latest: DriftReport[]; history: DriftReport[] }>("/v1/drift"),
  runDriftCheck: (windowMinutes = 720) =>
    request<{ reports: DriftReport[] }>("/v1/drift/check", {
      method: "POST",
      body: JSON.stringify({ window_minutes: windowMinutes }),
    }),
  getSimulatorStatus: () => request<SimulatorStatus>("/v1/simulator/status"),
  startSimulator: (config: Record<string, unknown>) =>
    request<SimulatorStatus>("/v1/simulator/start", {
      method: "POST",
      body: JSON.stringify(config),
    }),
  pauseSimulator: () => request<SimulatorStatus>("/v1/simulator/pause", { method: "POST" }),
  stopSimulator: () => request<SimulatorStatus>("/v1/simulator/stop", { method: "POST" }),
  generateAndReconcileSettlement: (runRecon: boolean) =>
    request<{
      source_name: string;
      rows_generated: number;
      run_id?: string;
      total_matched?: number;
      total_mismatch?: number;
    }>("/v1/simulator/settlement", {
      method: "POST",
      body: JSON.stringify({ run_reconciliation: runRecon, seed: Math.floor(Math.random() * 10000) }),
    }),
  downloadSampleSettlement: async () => {
    const adminKey = useUiStore.getState().adminKey;
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (adminKey) headers["X-Admin-Key"] = adminKey;
    const res = await fetch("/v1/simulator/settlement", {
      method: "POST",
      headers,
      body: JSON.stringify({ run_reconciliation: false, seed: Math.floor(Math.random() * 10000) }),
    });
    if (!res.ok) throw new ApiError(res.status, `HTTP_${res.status}`, "Failed to generate CSV");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "settlement-sample.csv";
    a.click();
    URL.revokeObjectURL(url);
  },
  getSystemInfo: () => request<SystemInfo>("/v1/system"),
};
