import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Activity, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { Card, Button, EmptyState } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ChartCard } from "@/components/ui/ChartCard";
import { PsiLine, DistributionOverlay } from "@/components/charts/Charts";
import { timeAgo } from "@/lib/utils";

const FEATURE_LABELS: Record<string, string> = {
  amount_minor: "Transaction Amount (paise)",
  hour_of_day: "Hour of Day (UTC)",
  events_per_minute: "Events per Minute",
};

export function DriftPage() {
  const qc = useQueryClient();

  const driftQuery = useQuery({
    queryKey: ["drift"],
    queryFn: api.getDrift,
  });

  const checkMutation = useMutation({
    mutationFn: () => api.runDriftCheck(720),
    onSuccess: (res) => {
      const drifted = res.reports.filter((r) => r.status === "DRIFT").length;
      const insuff = res.reports.filter((r) => r.status === "INSUFFICIENT_DATA").length;
      toast.success(
        `Drift check complete (${drifted} drifted, ${insuff} insufficient data)`,
      );
      qc.invalidateQueries({ queryKey: ["drift"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const latest = driftQuery.data?.latest ?? [];
  const history = driftQuery.data?.history ?? [];
  const hasValidPsi = history.some((r) => r.psi !== null);

  return (
    <div className="space-y-6">
      <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div>
          <h2 className="text-sm font-semibold">Population Stability Index (PSI)</h2>
          <p className="mt-0.5 text-xs text-muted">
            Compares baseline 12h vs current 12h window. Thresholds: &lt; 0.10 Stable · 0.10 – 0.25 Warning · &gt; 0.25 Drift. Requires min 30 events (10 min buckets for rate).
          </p>
        </div>
        <Button size="sm" loading={checkMutation.isPending} onClick={() => checkMutation.mutate()}>
          <RefreshCw className="h-3.5 w-3.5" />
          Run drift check
        </Button>
      </Card>

      {latest.length ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {latest.map((r) => (
            <Card key={r.feature} className="p-5">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="text-xs font-medium text-muted">
                    {FEATURE_LABELS[r.feature] ?? r.feature}
                  </div>
                  {r.psi === null || r.status === "INSUFFICIENT_DATA" ? (
                    <div className="mt-2 text-lg font-semibold text-muted">Insufficient data</div>
                  ) : (
                    <div className="mt-2 text-3xl font-bold tabular-nums">
                      {r.psi > 0.5 ? `>0.5` : r.psi.toFixed(4)}
                      {r.psi > 0.5 && (
                        <span className="ml-2 text-xs font-normal text-muted">
                          ({r.psi.toFixed(2)})
                        </span>
                      )}
                    </div>
                  )}
                </div>
                <StatusBadge status={r.status} />
              </div>
              <div className="mt-2 text-[11px] text-muted">Last checked {timeAgo(r.created_at)}</div>
              {r.psi === null || r.status === "INSUFFICIENT_DATA" ? (
                <div className="mt-4 flex h-[190px] items-center justify-center rounded-lg border border-dashed border-border bg-surface-2/40 px-4 text-center text-xs text-muted">
                  Not enough samples in baseline or current window to compute a reliable PSI score.
                </div>
              ) : (
                <div className="mt-4">
                  <DistributionOverlay report={r} />
                </div>
              )}
            </Card>
          ))}
        </div>
      ) : (
        <EmptyState
          icon={Activity}
          title="No drift reports yet"
          description="Click Run drift check above to compare the baseline 12h vs current 12h event windows."
        />
      )}

      <ChartCard
        title="PSI Over Time"
        subtitle="Warning threshold at 0.10 and Drift threshold at 0.25"
        loading={driftQuery.isLoading}
        empty={!hasValidPsi}
        emptyText="Insufficient data to plot PSI trend yet."
      >
        <PsiLine history={history} />
      </ChartCard>
    </div>
  );
}
