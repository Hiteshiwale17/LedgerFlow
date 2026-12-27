import {
  ResponsiveContainer,
  AreaChart,
  Area,
  LineChart,
  Line,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  Legend,
} from "recharts";
import type { TimeseriesPoint, DriftReport } from "@/lib/api";

const TOOLTIP_STYLE = {
  backgroundColor: "var(--surface)",
  border: "1px solid var(--border)",
  borderRadius: "10px",
  color: "var(--text)",
  fontSize: "12px",
  boxShadow: "0 10px 25px -10px rgba(0,0,0,0.2)",
};

function fmtTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  } catch {
    return iso;
  }
}

export function ThroughputArea({ data }: { data: TimeseriesPoint[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <AreaChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} labelFormatter={(v) => fmtTime(String(v))} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Area
          type="monotone"
          dataKey="ingest_rate"
          name="Ingest /s"
          stroke="var(--primary)"
          fill="var(--primary)"
          fillOpacity={0.14}
          strokeWidth={2}
          isAnimationActive={false}
        />
        <Area
          type="monotone"
          dataKey="throughput"
          name="Posted /s"
          stroke="var(--accent)"
          fill="var(--accent)"
          fillOpacity={0.14}
          strokeWidth={2}
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function StatusDonut({
  data,
}: {
  data: Array<{ name: string; value: number; color: string }>;
}) {
  const nonZero = data.filter((d) => d.value > 0);
  const display = nonZero.length ? nonZero : [{ name: "Empty", value: 1, color: "var(--border)" }];
  return (
    <div className="flex h-[240px] flex-col items-center justify-center gap-3">
      <ResponsiveContainer width="100%" height={180}>
        <PieChart>
          <Pie
            data={display}
            dataKey="value"
            nameKey="name"
            innerRadius={52}
            outerRadius={76}
            paddingAngle={2}
            isAnimationActive={false}
          >
            {display.map((entry, idx) => (
              <Cell key={idx} fill={entry.color} stroke="none" />
            ))}
          </Pie>
          <Tooltip contentStyle={TOOLTIP_STYLE} />
        </PieChart>
      </ResponsiveContainer>
      <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-xs">
        {data.map((d) => (
          <div key={d.name} className="flex items-center gap-1.5 text-muted">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: d.color }} />
            <span>{d.name}:</span>
            <span className="font-semibold text-text tabular-nums">{d.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function QueueLine({ data }: { data: TimeseriesPoint[] }) {
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} labelFormatter={(v) => fmtTime(String(v))} />
        <Line
          type="monotone"
          dataKey="queue_depth"
          name="Queue depth"
          stroke="var(--info)"
          strokeWidth={2}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function LatencyLines({ data }: { data: TimeseriesPoint[] }) {
  // Show real gaps (null) when there is no new traffic in a bucket
  const points = data.map((p, idx) => {
    const prev = idx > 0 ? data[idx - 1] : null;
    const hasActivity = prev ? p.posted > prev.posted || p.queue_depth > 0 : p.posted > 0;
    return {
      ts: p.ts,
      p50_ms: hasActivity && p.p50_ms > 0 ? p.p50_ms : null,
      p95_ms: hasActivity && p.p95_ms > 0 ? p.p95_ms : null,
      p99_ms: hasActivity && p.p99_ms > 0 ? p.p99_ms : null,
    };
  });
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
          unit="ms"
        />
        <Tooltip contentStyle={TOOLTIP_STYLE} labelFormatter={(v) => fmtTime(String(v))} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Line type="monotone" dataKey="p50_ms" name="p50" stroke="var(--success)" strokeWidth={1.8} dot={false} connectNulls={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="p95_ms" name="p95" stroke="var(--warning)" strokeWidth={1.8} dot={false} connectNulls={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="p99_ms" name="p99" stroke="var(--danger)" strokeWidth={1.8} dot={false} connectNulls={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function RetriesDlqBars({ data }: { data: TimeseriesPoint[] }) {
  // Show per-interval NEW retries and NEW DLQ events (deltas) instead of misleading cumulative walls
  const deltas = data.map((p, idx) => {
    const prev = idx > 0 ? data[idx - 1] : null;
    const newRetries = prev ? Math.max(0, p.retried - prev.retried) : 0;
    const newDlq = prev ? Math.max(0, p.dlq - prev.dlq) : 0;
    return {
      ts: p.ts,
      new_retries: newRetries,
      new_dlq: newDlq,
    };
  });
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={deltas} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          dataKey="ts"
          tickFormatter={fmtTime}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis
          allowDecimals={false}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip contentStyle={TOOLTIP_STYLE} labelFormatter={(v) => fmtTime(String(v))} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Line
          type="monotone"
          dataKey="new_retries"
          name="New retries"
          stroke="var(--warning)"
          strokeWidth={2}
          dot={{ r: 2.5 }}
          activeDot={{ r: 4 }}
          isAnimationActive={false}
        />
        <Line
          type="monotone"
          dataKey="new_dlq"
          name="New DLQ"
          stroke="var(--danger)"
          strokeWidth={2}
          dot={{ r: 2.5 }}
          activeDot={{ r: 4 }}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function ScoreHistogram({ data }: { data: Array<{ bin: string; count: number }> }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="bin" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Bar dataKey="count" name="Mismatches" fill="var(--primary)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function ScatterAnomaly({
  data,
}: {
  data: Array<{ diff_ratio: number; score: number; is_anomaly: boolean; mismatch_type: string }>;
}) {
  const normal = data.filter((d) => !d.is_anomaly);
  const anomalies = data.filter((d) => d.is_anomaly);
  return (
    <ResponsiveContainer width="100%" height={240}>
      <ScatterChart margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          type="number"
          dataKey="diff_ratio"
          name="Diff ratio"
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis
          type="number"
          dataKey="score"
          name="Score"
          domain={[0, 1]}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ strokeDasharray: "3 3" }} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Scatter name="Normal" data={normal} fill="var(--muted)" fillOpacity={0.65} isAnimationActive={false} />
        <Scatter name="Suspicious" data={anomalies} fill="var(--danger)" isAnimationActive={false} />
      </ScatterChart>
    </ResponsiveContainer>
  );
}

const PSI_CAP = 0.5;

function fmtAxisMs(ms: number): string {
  try {
    return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return String(ms);
  }
}

export function PsiLine({ history }: { history: DriftReport[] }) {
  // Pivot by real numeric timestamp (ms) and cap displayed Y at 0.5
  const byTs = new Map<number, Record<string, number>>();
  for (const r of history) {
    if (r.psi === null) continue;
    const ms = new Date(r.created_at).getTime();
    if (!Number.isFinite(ms)) continue;
    if (!byTs.has(ms)) byTs.set(ms, { ts_ms: ms });
    const entry = byTs.get(ms)!;
    entry[r.feature] = Number(Math.min(r.psi, PSI_CAP).toFixed(4));
    entry[`${r.feature}_raw`] = Number(r.psi.toFixed(4));
  }
  const rows = Array.from(byTs.values()).sort((a, b) => a.ts_ms - b.ts_ms);

  return (
    <ResponsiveContainer width="100%" height={270}>
      <LineChart data={rows} margin={{ top: 16, right: 28, left: -8, bottom: 8 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis
          dataKey="ts_ms"
          type="number"
          scale="time"
          domain={["dataMin", "dataMax"]}
          tickFormatter={fmtAxisMs}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          minTickGap={36}
          axisLine={false}
          tickLine={false}
        />
        <YAxis
          domain={[0, PSI_CAP]}
          ticks={[0, 0.1, 0.25, 0.5]}
          tickFormatter={(v: number) => (v >= PSI_CAP ? ">0.5" : String(v))}
          tick={{ fill: "var(--muted)", fontSize: 11 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip
          contentStyle={TOOLTIP_STYLE}
          labelFormatter={(v) => fmtTime(new Date(Number(v)).toISOString())}
          formatter={(_value: number, name: string, item) => {
            const rawKey = `${String(item?.dataKey ?? "")}_raw`;
            const payload = item?.payload as Record<string, number> | undefined;
            const raw = payload?.[rawKey];
            if (raw !== undefined && raw > PSI_CAP) {
              return [`>0.5 (${raw.toFixed(2)})`, name];
            }
            return [raw !== undefined ? raw.toFixed(4) : "—", name];
          }}
        />
        <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} />
        <ReferenceLine
          y={0.1}
          stroke="var(--warning)"
          strokeDasharray="4 4"
          label={{ value: "Warn 0.10", position: "insideBottomRight", fill: "var(--warning)", fontSize: 10 }}
        />
        <ReferenceLine
          y={0.25}
          stroke="var(--danger)"
          strokeDasharray="4 4"
          label={{ value: "Drift 0.25", position: "insideTopRight", fill: "var(--danger)", fontSize: 10 }}
        />
        <Line type="monotone" dataKey="amount_minor" name="Amount" stroke="var(--primary)" strokeWidth={2} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="hour_of_day" name="Hour of day" stroke="var(--accent)" strokeWidth={2} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="events_per_minute" name="Events /min" stroke="var(--info)" strokeWidth={2} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function DistributionOverlay({ report }: { report: DriftReport }) {
  const data = report.baseline_hist.map((b, i) => ({
    bin: `B${i + 1}`,
    baseline: Number((b * 100).toFixed(1)),
    current: Number(((report.current_hist[i] ?? 0) * 100).toFixed(1)),
  }));
  return (
    <ResponsiveContainer width="100%" height={190}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="bin" tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: "var(--muted)", fontSize: 10 }} axisLine={false} tickLine={false} unit="%" />
        <Tooltip contentStyle={TOOLTIP_STYLE} />
        <Legend wrapperStyle={{ fontSize: 10 }} />
        <Bar dataKey="baseline" name="Baseline %" fill="var(--muted)" fillOpacity={0.55} radius={[3, 3, 0, 0]} isAnimationActive={false} />
        <Bar dataKey="current" name="Current %" fill="var(--primary)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
