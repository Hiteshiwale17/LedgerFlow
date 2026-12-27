import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ShieldAlert, Sparkles, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { KpiCard } from "@/components/ui/KpiCard";
import { ChartCard } from "@/components/ui/ChartCard";
import { Card, Button, EmptyState } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ScoreHistogram, ScatterAnomaly } from "@/components/charts/Charts";
import { formatInr } from "@/lib/utils";

export function AnomaliesPage() {
  const qc = useQueryClient();
  const [onlyAnomalies, setOnlyAnomalies] = useState(false);

  const query = useQuery({
    queryKey: ["anomalies", onlyAnomalies],
    queryFn: () => api.getAnomalies(onlyAnomalies),
  });

  const scoreMutation = useMutation({
    mutationFn: (retrain: boolean) => api.scoreAnomalies(retrain),
    onSuccess: (res) => {
      toast.success(
        `Scored ${res.scored_count} mismatches (${res.anomalies_found} suspicious) using ${res.model_version}`,
      );
      qc.invalidateQueries({ queryKey: ["anomalies"] });
      qc.invalidateQueries({ queryKey: ["recon-mismatches"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const data = query.data;
  const m = data?.metrics ?? {};

  return (
    <div className="space-y-6">
      <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold">IsolationForest Anomaly Layer</h2>
            {data?.model_version && (
              <span className="rounded-full bg-primary/10 px-2.5 py-0.5 font-mono text-[11px] font-medium text-primary">
                {data.model_version}
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-muted">
            Chronological 70/30 train/test split on synthetic labelled anomalies. Threshold tuned on train set only.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={scoreMutation.isPending}
            onClick={() => scoreMutation.mutate(true)}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retrain &amp; Score
          </Button>
          <Button
            size="sm"
            loading={scoreMutation.isPending}
            onClick={() => scoreMutation.mutate(false)}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Re-score Unscored
          </Button>
        </div>
      </Card>

      {/* Evaluation Metric Cards */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <KpiCard
          label="Precision"
          value={m.precision !== undefined ? `${(m.precision * 100).toFixed(1)}%` : "—"}
          sublabel="Held-out newest 30% (4% anomaly rate)"
          tone="primary"
          loading={query.isLoading}
        />
        <KpiCard
          label="Recall"
          value={m.recall !== undefined ? `${(m.recall * 100).toFixed(1)}%` : "—"}
          sublabel="Anomalies caught"
          tone="success"
          loading={query.isLoading}
        />
        <KpiCard
          label="F1 Score"
          value={m.f1 !== undefined ? m.f1.toFixed(3) : "—"}
          sublabel={m.pr_auc !== undefined ? `PR-AUC: ${m.pr_auc.toFixed(3)}` : "Time-based split"}
          tone="info"
          loading={query.isLoading}
        />
        <KpiCard
          label="Flagged / Scored"
          value={`${data?.anomaly_count ?? 0} / ${data?.total_scored ?? 0}`}
          sublabel={data?.threshold ? `Threshold: ${data.threshold.toFixed(2)}` : "Run scoring first"}
          tone={data && data.anomaly_count > 0 ? "danger" : "default"}
          icon={ShieldAlert}
          loading={query.isLoading}
        />
      </div>

      {/* Baseline Comparison Table */}
      {m.baselines && (
        <Card className="overflow-hidden">
          <div className="border-b border-border px-5 py-3.5">
            <h3 className="text-sm font-semibold">
              Model vs Simple Baselines{" "}
              {m.multi_seed
                ? `(${m.multi_seed.seeds.length} seeds, mean ± std, ${m.multi_seed.total_test_positives} total anomalies)`
                : "(Held-Out Test Set)"}
            </h3>
            <p className="mt-0.5 text-xs text-muted">
              Harder synthetic data: includes subtle small-diff anomalies (3–15%) and legitimate large mismatches (45–95%).
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-surface-2 text-[11px] uppercase text-muted">
                <tr>
                  <th className="px-4 py-2.5">Method</th>
                  <th className="px-4 py-2.5 text-right">Precision</th>
                  <th className="px-4 py-2.5 text-right">Recall</th>
                  <th className="px-4 py-2.5 text-right">F1</th>
                  <th className="px-4 py-2.5 text-right">PR-AUC</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {m.multi_seed ? (
                  (["isolation_forest", "flag_all", "rule_diff_ratio_gt_08"] as const).map((key) => {
                    const row = m.multi_seed!.summary[key];
                    if (!row) return null;
                    const label =
                      key === "isolation_forest"
                        ? "IsolationForest (ours)"
                        : key === "flag_all"
                          ? "Baseline: flag-all"
                          : "Baseline: diff_ratio > 0.8";
                    return (
                      <tr
                        key={key}
                        className={key === "isolation_forest" ? "bg-primary/5 font-semibold" : "hover:bg-surface-2/40"}
                      >
                        <td className="px-4 py-2.5 font-mono">{label}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">
                          {(row.precision.mean * 100).toFixed(1)}% ± {(row.precision.std * 100).toFixed(1)}%
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums">
                          {(row.recall.mean * 100).toFixed(1)}% ± {(row.recall.std * 100).toFixed(1)}%
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums">
                          {row.f1.mean.toFixed(3)} ± {row.f1.std.toFixed(3)}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums">
                          {row.pr_auc.mean.toFixed(3)} ± {row.pr_auc.std.toFixed(3)}
                        </td>
                      </tr>
                    );
                  })
                ) : (
                  <>
                    <tr className="bg-primary/5 font-semibold">
                      <td className="px-4 py-2.5">IsolationForest (ours)</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{((m.precision ?? 0) * 100).toFixed(1)}%</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{((m.recall ?? 0) * 100).toFixed(1)}%</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{(m.f1 ?? 0).toFixed(3)}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{(m.pr_auc ?? 0).toFixed(3)}</td>
                    </tr>
                    {Object.values(m.baselines).map((b) => (
                      <tr key={b.name} className="hover:bg-surface-2/40">
                        <td className="px-4 py-2.5 font-mono text-muted">
                          {b.name === "flag_all" ? "Baseline: flag-all" : "Baseline: diff_ratio > 0.8"}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{(b.precision * 100).toFixed(1)}%</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{(b.recall * 100).toFixed(1)}%</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{b.f1.toFixed(3)}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{b.pr_auc.toFixed(3)}</td>
                      </tr>
                    ))}
                  </>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <ChartCard
          title="Score Distribution"
          subtitle="Normalized anomaly score (0 = normal, 1 = anomalous)"
          loading={query.isLoading}
          empty={!(data?.histogram.length)}
          emptyText="Run reconciliation and click Re-score to populate score histogram."
        >
          <ScoreHistogram data={data?.histogram ?? []} />
        </ChartCard>
        <ChartCard
          title="Diff Ratio vs Anomaly Score"
          subtitle="Suspicious mismatches highlighted in red"
          loading={query.isLoading}
          empty={!(data?.scatter.length)}
          emptyText="Score mismatches to inspect scatter distribution."
        >
          <ScatterAnomaly data={data?.scatter ?? []} />
        </ChartCard>
      </div>

      {/* Top Suspicious Table */}
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <h3 className="text-sm font-semibold">Scored Mismatches</h3>
          <label className="flex items-center gap-2 text-xs text-muted cursor-pointer">
            <input
              type="checkbox"
              checked={onlyAnomalies}
              onChange={(e) => setOnlyAnomalies(e.target.checked)}
            />
            Suspicious only
          </label>
        </div>
        {!(data?.items.length) ? (
          <div className="p-6">
            <EmptyState
              title="No scored mismatches yet"
              description="Generate a reconciliation run first, then click Re-score."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-surface-2 text-[11px] uppercase text-muted">
                <tr>
                  <th className="px-4 py-3">External Ref</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3 text-right">Abs Diff</th>
                  <th className="px-4 py-3 text-right">Diff Ratio</th>
                  <th className="px-4 py-3">Score</th>
                  <th className="px-4 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.items.slice(0, 50).map((item) => (
                  <tr key={item.id} className="hover:bg-surface-2/40">
                    <td className="px-4 py-2.5 font-mono">{item.external_ref || "—"}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={item.mismatch_type} /></td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatInr(item.abs_diff)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{(item.diff_ratio * 100).toFixed(1)}%</td>
                    <td className="px-4 py-2.5 w-40">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 flex-1 rounded-full bg-surface-2 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${item.is_anomaly ? "bg-danger" : "bg-primary"}`}
                            style={{ width: `${Math.round(item.score * 100)}%` }}
                          />
                        </div>
                        <span className="tabular-nums font-medium">{item.score.toFixed(2)}</span>
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={item.is_anomaly ? "ANOMALY" : "NORMAL"} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
