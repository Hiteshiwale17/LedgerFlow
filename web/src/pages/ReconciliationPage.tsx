import { useState, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { UploadCloud, Download, Sparkles } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Card, Button, Select, EmptyState, Skeleton } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { StatusDonut } from "@/components/charts/Charts";
import { formatInr, timeAgo } from "@/lib/utils";

export function ReconciliationPage() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [conflictBanner, setConflictBanner] = useState<string | null>(null);

  const runsQuery = useQuery({
    queryKey: ["recon-runs"],
    queryFn: api.listReconRuns,
  });

  const activeRunId = selectedRunId ?? runsQuery.data?.items[0]?.id ?? null;

  const runDetailQuery = useQuery({
    queryKey: ["recon-run", activeRunId],
    queryFn: () => api.getReconRun(activeRunId!),
    enabled: Boolean(activeRunId),
  });

  const mismatchesQuery = useQuery({
    queryKey: ["recon-mismatches", activeRunId, typeFilter],
    queryFn: () => api.getReconMismatches(activeRunId!, typeFilter || undefined),
    enabled: Boolean(activeRunId),
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => api.uploadSettlement(file, 0),
    onSuccess: (res) => {
      setConflictBanner(null);
      toast.success(
        `Reconciled ${res.run.source_name}: ${res.run.total_matched} matched, ${res.run.total_mismatch} mismatched`,
      );
      setSelectedRunId(res.run.id);
      qc.invalidateQueries({ queryKey: ["recon-runs"] });
    },
    onError: (err: unknown) => {
      if (err instanceof ApiError && err.status === 409) {
        setConflictBanner(err.message);
        toast.warning(err.message);
      } else {
        setConflictBanner(null);
        toast.error(err instanceof Error ? err.message : "Upload failed");
      }
    },
  });

  const autoGenMutation = useMutation({
    mutationFn: () => api.generateAndReconcileSettlement(true),
    onSuccess: (res) => {
      toast.success(`Generated & reconciled ${res.rows_generated} rows (${res.total_mismatch} mismatches)`);
      if (res.run_id) setSelectedRunId(res.run_id);
      qc.invalidateQueries({ queryKey: ["recon-runs"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const handleFiles = (files: FileList | null) => {
    if (!files || !files.length) return;
    uploadMutation.mutate(files[0]);
  };

  const detail = runDetailQuery.data;
  const donutData = [
    { name: "Amount diff", value: detail?.by_type?.AMOUNT_DIFF ?? 0, color: "var(--danger)" },
    { name: "Missing in bank", value: detail?.by_type?.MISSING_IN_SETTLEMENT ?? 0, color: "var(--info)" },
    { name: "Missing in ledger", value: detail?.by_type?.MISSING_IN_LEDGER ?? 0, color: "var(--warning)" },
  ];

  return (
    <div className="space-y-6">
      {/* Upload zone */}
      {conflictBanner && (
        <Card className="border-warning/30 bg-warning/10 px-4 py-3 text-xs text-warning">
          <strong>Blocked (409):</strong> {conflictBanner}
        </Card>
      )}
      <Card className="p-5">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            handleFiles(e.dataTransfer.files);
          }}
          className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
            dragActive ? "border-primary bg-primary/5" : "border-border bg-surface-2/40"
          }`}
        >
          <UploadCloud className="h-8 w-8 text-primary mb-2" />
          <p className="text-sm font-medium text-text">Drag &amp; drop a bank settlement CSV</p>
          <p className="mt-1 text-xs text-muted">
            Columns: <code className="font-mono">external_ref, amount_minor, settled_at</code>. Duplicate files are rejected by SHA-256 hash guard.
          </p>
          <input
            ref={fileRef}
            type="file"
            accept=".csv"
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            <Button size="sm" loading={uploadMutation.isPending} onClick={() => fileRef.current?.click()}>
              Upload CSV
            </Button>
            <Button
              size="sm"
              variant="secondary"
              loading={autoGenMutation.isPending}
              onClick={() => autoGenMutation.mutate()}
            >
              <Sparkles className="h-3.5 w-3.5" />
              Generate &amp; Reconcile
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() =>
                api.downloadSampleSettlement().catch((e: Error) => toast.error(e.message))
              }
            >
              <Download className="h-3.5 w-3.5" />
              Download Sample CSV
            </Button>
          </div>
        </div>
      </Card>

      {/* Run history + selected summary */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <h3 className="mb-3 text-sm font-semibold">Reconciliation Run History</h3>
          {runsQuery.isLoading ? (
            <Skeleton className="h-40 w-full" />
          ) : !(runsQuery.data?.items.length) ? (
            <EmptyState
              title="No reconciliation runs yet"
              description="Upload a settlement CSV or click Generate & Reconcile above."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-surface-2 text-[11px] uppercase text-muted">
                  <tr>
                    <th className="px-3 py-2">Source</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2 text-right">Matched</th>
                    <th className="px-3 py-2 text-right">Mismatches</th>
                    <th className="px-3 py-2">Started</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {runsQuery.data.items.map((r) => (
                    <tr
                      key={r.id}
                      onClick={() => setSelectedRunId(r.id)}
                      className={`cursor-pointer transition-colors hover:bg-surface-2/60 ${
                        activeRunId === r.id ? "bg-primary/5" : ""
                      }`}
                    >
                      <td className="px-3 py-2.5 font-medium truncate max-w-[180px]">{r.source_name}</td>
                      <td className="px-3 py-2.5"><StatusBadge status={r.status} /></td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-success font-semibold">{r.total_matched}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-danger font-semibold">{r.total_mismatch}</td>
                      <td className="px-3 py-2.5 text-muted">{timeAgo(r.started_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card className="p-5">
          <h3 className="mb-2 text-sm font-semibold">Mismatches by Type</h3>
          {detail ? (
            <StatusDonut data={donutData} />
          ) : (
            <EmptyState title="Select a run" description="Breakdown will appear here." />
          )}
        </Card>
      </div>

      {/* Mismatches table */}
      {activeRunId && (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
            <h3 className="text-sm font-semibold">Detected Mismatches</h3>
            <Select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
              <option value="">All types</option>
              <option value="AMOUNT_DIFF">Amount diff</option>
              <option value="MISSING_IN_SETTLEMENT">Missing in bank</option>
              <option value="MISSING_IN_LEDGER">Missing in ledger</option>
            </Select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-surface-2 text-[11px] uppercase text-muted">
                <tr>
                  <th className="px-4 py-3">External Ref</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3 text-right">Ledger</th>
                  <th className="px-4 py-3 text-right">Settled</th>
                  <th className="px-4 py-3">Anomaly Score</th>
                  <th className="px-4 py-3">Flag</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(mismatchesQuery.data?.items ?? []).map((m) => (
                  <tr key={m.id} className="hover:bg-surface-2/40">
                    <td className="px-4 py-2.5 font-mono">{m.external_ref || "—"}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={m.mismatch_type} /></td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatInr(m.ledger_amount)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatInr(m.settled_amount)}</td>
                    <td className="px-4 py-2.5 w-44">
                      {m.anomaly_score !== null ? (
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 flex-1 rounded-full bg-surface-2 overflow-hidden">
                            <div
                              className={`h-full rounded-full ${m.is_anomaly ? "bg-danger" : "bg-primary"}`}
                              style={{ width: `${Math.round(m.anomaly_score * 100)}%` }}
                            />
                          </div>
                          <span className="tabular-nums font-medium">{m.anomaly_score.toFixed(2)}</span>
                        </div>
                      ) : (
                        <span className="text-muted">Unscored</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      {m.is_anomaly === null ? (
                        <span className="text-muted">—</span>
                      ) : (
                        <StatusBadge status={m.is_anomaly ? "ANOMALY" : "NORMAL"} />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
