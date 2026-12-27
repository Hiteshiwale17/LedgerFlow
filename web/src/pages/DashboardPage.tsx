import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useOutletContext, Link } from "react-router-dom";
import {
  Activity,
  CheckCircle2,
  Clock,
  CopyCheck,
  AlertOctagon,
  Gauge,
  Zap,
  Server,
  Database,
  Play,
} from "lucide-react";
import { api } from "@/lib/api";
import type { LivePayload } from "@/hooks/useLiveStream";
import { KpiCard } from "@/components/ui/KpiCard";
import { ChartCard } from "@/components/ui/ChartCard";
import { Button, Card } from "@/components/ui/primitives";
import {
  ThroughputArea,
  StatusDonut,
  QueueLine,
  LatencyLines,
  RetriesDlqBars,
} from "@/components/charts/Charts";
import { formatInr, formatNumber, formatDuration } from "@/lib/utils";

export function DashboardPage() {
  const { liveData } = useOutletContext<{ liveData: LivePayload | null }>();
  const [windowKey, setWindowKey] = useState<"15m" | "1h" | "24h">("15m");

  const overviewQuery = useQuery({
    queryKey: ["overview"],
    queryFn: api.getOverview,
    refetchInterval: 5000,
  });

  const tsQuery = useQuery({
    queryKey: ["timeseries", windowKey],
    queryFn: () => api.getTimeseries(windowKey),
    refetchInterval: 5000,
  });

  const ov = liveData?.overview ?? overviewQuery.data;
  const points = tsQuery.data?.points ?? [];
  const loading = !ov && overviewQuery.isLoading;

  const statusDistribution = [
    { name: "Received", value: ov?.queued ?? 0, color: "var(--info)" },
    { name: "Processing", value: ov?.in_flight ?? 0, color: "var(--warning)" },
    { name: "Posted", value: ov?.posted ?? 0, color: "var(--success)" },
    { name: "DLQ", value: ov?.dlq ?? 0, color: "var(--danger)" },
  ];

  return (
    <div className="space-y-6">
      {/* System health strip */}
      <Card className="flex flex-wrap items-center justify-between gap-4 px-5 py-3">
        <div className="flex flex-wrap items-center gap-5 text-xs">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-success" />
            <span className="text-muted">PostgreSQL:</span>
            <span className="font-semibold text-success">Ready</span>
          </div>
          <div className="flex items-center gap-2">
            <Server className="h-4 w-4 text-primary" />
            <span className="text-muted">Workers alive:</span>
            <span className="font-semibold text-text tabular-nums">{ov?.active_workers ?? 0}</span>
          </div>
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-success" />
            <span className="text-muted">Ledger:</span>
            <span className="font-semibold text-text tabular-nums">
              {formatInr(ov?.ledger_debit_minor)} DR = {formatInr(ov?.ledger_credit_minor)} CR
            </span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg border border-border bg-surface-2 p-0.5 text-xs">
            {(["15m", "1h", "24h"] as const).map((w) => (
              <button
                key={w}
                onClick={() => setWindowKey(w)}
                className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                  windowKey === w ? "bg-surface text-text shadow-sm" : "text-muted hover:text-text"
                }`}
              >
                {w}
              </button>
            ))}
          </div>
          <Link to="/simulator">
            <Button size="sm" variant="primary">
              <Play className="h-3.5 w-3.5" />
              Simulator
            </Button>
          </Link>
        </div>
      </Card>

      {/* KPI Grid */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <KpiCard
          label="Ingested Events"
          value={formatNumber(ov?.ingested)}
          sublabel="Unique idempotency keys"
          tone="primary"
          icon={Activity}
          sparkData={points.slice(-16).map((p) => p.ingested)}
          loading={loading}
        />
        <KpiCard
          label="Posted to Ledger"
          value={formatNumber(ov?.posted)}
          sublabel="Double-entry committed"
          tone="success"
          icon={CheckCircle2}
          sparkData={points.slice(-16).map((p) => p.posted)}
          loading={loading}
        />
        <KpiCard
          label="In Flight / Queued"
          value={`${formatNumber(ov?.in_flight)} / ${formatNumber(ov?.queued)}`}
          sublabel="Active leases / awaiting claim"
          tone="info"
          icon={Clock}
          sparkData={points.slice(-16).map((p) => p.queue_depth)}
          loading={loading}
        />
        <KpiCard
          label="DLQ Size"
          value={formatNumber(ov?.dlq)}
          sublabel="Needs inspection or replay"
          tone={ov && ov.dlq > 0 ? "danger" : "default"}
          icon={AlertOctagon}
          sparkData={points.slice(-16).map((p) => p.dlq)}
          loading={loading}
        />
        <KpiCard
          label="Duplicates Blocked"
          value={formatNumber(ov?.duplicates_served)}
          sublabel="Served 200 Idempotent-Replay"
          tone="info"
          icon={CopyCheck}
          sparkData={points.slice(-16).map((p) => p.duplicates_served)}
          loading={loading}
        />
        <KpiCard
          label="Error Rate"
          value={`${(ov?.error_rate ?? 0).toFixed(2)}%`}
          sublabel="DLQ / total ingested"
          tone={ov && ov.error_rate > 5 ? "danger" : "default"}
          icon={AlertOctagon}
          loading={loading}
        />
        <KpiCard
          label="p95 Latency"
          value={formatDuration(ov?.p95_ms)}
          sublabel={`p50: ${formatDuration(ov?.p50_ms)} · p99: ${formatDuration(ov?.p99_ms)}`}
          tone="warning"
          icon={Gauge}
          sparkData={points.slice(-16).map((p) => p.p95_ms)}
          loading={loading}
        />
        <KpiCard
          label="Throughput"
          value={`${(ov?.throughput_per_sec ?? 0).toFixed(1)}/s`}
          sublabel="Posted events/sec (last 60s)"
          tone="success"
          icon={Zap}
          sparkData={points.slice(-16).map((p) => p.throughput)}
          loading={loading}
        />
      </div>

      {/* Primary Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <ChartCard
          className="lg:col-span-2"
          title="Throughput Over Time"
          subtitle="Ingested vs posted events per second"
          loading={tsQuery.isLoading}
          empty={!points.length}
        >
          <ThroughputArea data={points} />
        </ChartCard>
        <ChartCard
          title="Status Distribution"
          subtitle="Current lifecycle breakdown"
          loading={loading}
        >
          <StatusDonut data={statusDistribution} />
        </ChartCard>
      </div>

      {/* Secondary Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <ChartCard
          title="Queue Depth"
          subtitle="Pending RECEIVED + bounded buffer"
          loading={tsQuery.isLoading}
          empty={!points.length}
        >
          <QueueLine data={points} />
        </ChartCard>
        <ChartCard
          title="Processing Latency"
          subtitle="p50 / p95 / p99 (processed_at - received_at)"
          loading={tsQuery.isLoading}
          empty={!points.length}
        >
          <LatencyLines data={points} />
        </ChartCard>
        <ChartCard
          title="Failures per Interval"
          subtitle={`New retries & DLQ per bucket (totals: ${ov?.retries ?? 0} retries, ${ov?.dlq ?? 0} DLQ)`}
          loading={tsQuery.isLoading}
          empty={!points.length}
        >
          <RetriesDlqBars data={points} />
        </ChartCard>
      </div>
    </div>
  );
}
