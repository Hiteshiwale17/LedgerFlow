import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Play, Pause, Square, Lock, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { useUiStore } from "@/store/uiStore";
import { Card, Button, ConfirmDialog } from "@/components/ui/primitives";
import { KpiCard } from "@/components/ui/KpiCard";
import { formatNumber } from "@/lib/utils";

export function SimulatorPage() {
  const qc = useQueryClient();
  const adminKey = useUiStore((s) => s.adminKey);
  const [confirmStop, setConfirmStop] = useState(false);

  const [cfg, setCfg] = useState({
    rate: 25,
    duration_seconds: 60,
    duplicate_rate: 0.05,
    bad_data_rate: 0.01,
    retryable_failure_rate: 0.03,
    permanent_failure_rate: 0.01,
    burst_mode: false,
    anomaly_rate: 0.03,
    drift_shift: false,
    seed: 42,
  });

  const statusQuery = useQuery({
    queryKey: ["sim-status"],
    queryFn: api.getSimulatorStatus,
    refetchInterval: 1000,
  });

  const sysQuery = useQuery({
    queryKey: ["system-info"],
    queryFn: api.getSystemInfo,
  });

  const startMutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.startSimulator(payload),
    onSuccess: () => {
      toast.success("Simulator started — watch Dashboard charts update live!");
      qc.invalidateQueries({ queryKey: ["sim-status"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const pauseMutation = useMutation({
    mutationFn: api.pauseSimulator,
    onSuccess: (res) => toast.info(res.paused ? "Simulator paused" : "Simulator resumed"),
    onError: (err: Error) => toast.error(err.message),
  });

  const stopMutation = useMutation({
    mutationFn: api.stopSimulator,
    onSuccess: () => {
      setConfirmStop(false);
      toast.success("Simulator stopped");
      qc.invalidateQueries({ queryKey: ["sim-status"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const settleMutation = useMutation({
    mutationFn: () => api.generateAndReconcileSettlement(true),
    onSuccess: (res) => {
      toast.success(`Settlement reconciled: ${res.total_matched} matched, ${res.total_mismatch} mismatches`);
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const sim = statusQuery.data;
  const locked = Boolean(sysQuery.data?.admin_key_required && !adminKey);

  return (
    <div className="space-y-6">
      {locked && (
        <Card className="flex items-center gap-3 border-warning/30 bg-warning/10 p-4 text-sm text-warning">
          <Lock className="h-4 w-4 shrink-0" />
          <span>
            This deployment requires an <code className="font-mono">X-Admin-Key</code> to start the simulator. Click the lock icon in the top bar to unlock.
          </span>
        </Card>
      )}

      {/* Live counters */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
        <KpiCard
          label="State"
          value={sim?.running ? (sim.paused ? "Paused" : "Running") : "Idle"}
          tone={sim?.running ? (sim.paused ? "warning" : "success") : "default"}
        />
        <KpiCard
          label="Rate (Actual / Target)"
          value={`${(sim?.actual_rate ?? 0).toFixed(1)}/s`}
          sublabel={`Target: ${sim?.target_rate ?? cfg.rate}/s`}
          tone="primary"
        />
        <KpiCard label="Sent" value={formatNumber(sim?.sent)} sublabel={`${sim?.elapsed_seconds ?? 0}s elapsed`} />
        <KpiCard label="Created" value={formatNumber(sim?.created)} tone="success" />
        <KpiCard label="Duplicates Blocked" value={formatNumber(sim?.duplicates_blocked)} tone="info" />
        <KpiCard label="Rejected / Shed" value={`${formatNumber(sim?.rejected)} / ${formatNumber(sim?.shed)}`} tone="warning" />
      </div>

      {/* Presets */}
      <Card className="p-5">
        <h3 className="mb-3 text-sm font-semibold">One-Click Scenario Presets</h3>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-5">
          {(sim?.scenarios ?? []).map((sc) => (
            <button
              key={sc.name}
              disabled={locked}
              onClick={() => {
                setCfg({
                  rate: sc.rate,
                  duration_seconds: sc.duration_seconds,
                  duplicate_rate: sc.duplicate_rate,
                  bad_data_rate: sc.bad_data_rate,
                  retryable_failure_rate: sc.retryable_failure_rate,
                  permanent_failure_rate: sc.permanent_failure_rate,
                  burst_mode: sc.burst_mode,
                  anomaly_rate: sc.anomaly_rate,
                  drift_shift: sc.drift_shift,
                  seed: cfg.seed,
                });
                startMutation.mutate({ ...sc, seed: cfg.seed, scenario: sc.name });
              }}
              className="flex flex-col items-start rounded-xl border border-border bg-surface-2/40 p-3.5 text-left transition-colors hover:border-primary hover:bg-primary/5 disabled:opacity-50"
            >
              <div className="text-xs font-semibold text-text">{sc.title}</div>
              <p className="mt-1 text-[11px] leading-snug text-muted">{sc.description}</p>
              <span className="mt-2 font-mono text-[10px] text-primary">{sc.rate} ev/s · {sc.duration_seconds}s</span>
            </button>
          ))}
        </div>
      </Card>

      {/* Manual controls */}
      <Card className="p-6">
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
          <SliderControl
            label="Target Rate (events/sec)"
            value={cfg.rate}
            min={1}
            max={sim?.max_rate ?? 200}
            step={1}
            display={`${cfg.rate} /s`}
            onChange={(rate) => setCfg({ ...cfg, rate })}
          />
          <SliderControl
            label="Duration (seconds)"
            value={cfg.duration_seconds}
            min={5}
            max={sim?.max_seconds ?? 300}
            step={5}
            display={`${cfg.duration_seconds}s`}
            onChange={(duration_seconds) => setCfg({ ...cfg, duration_seconds })}
          />
          <SliderControl
            label="Duplicate Rate"
            value={cfg.duplicate_rate}
            min={0}
            max={0.5}
            step={0.01}
            display={`${Math.round(cfg.duplicate_rate * 100)}%`}
            onChange={(duplicate_rate) => setCfg({ ...cfg, duplicate_rate })}
          />
          <SliderControl
            label="Retryable Failure Rate"
            value={cfg.retryable_failure_rate}
            min={0}
            max={0.6}
            step={0.01}
            display={`${Math.round(cfg.retryable_failure_rate * 100)}%`}
            onChange={(retryable_failure_rate) => setCfg({ ...cfg, retryable_failure_rate })}
          />
          <SliderControl
            label="Permanent Failure Rate"
            value={cfg.permanent_failure_rate}
            min={0}
            max={0.3}
            step={0.01}
            display={`${Math.round(cfg.permanent_failure_rate * 100)}%`}
            onChange={(permanent_failure_rate) => setCfg({ ...cfg, permanent_failure_rate })}
          />
          <SliderControl
            label="Anomaly Injection Rate"
            value={cfg.anomaly_rate}
            min={0}
            max={0.4}
            step={0.01}
            display={`${Math.round(cfg.anomaly_rate * 100)}%`}
            onChange={(anomaly_rate) => setCfg({ ...cfg, anomaly_rate })}
          />
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-6 text-xs">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.burst_mode}
              onChange={(e) => setCfg({ ...cfg, burst_mode: e.target.checked })}
            />
            Burst mode (3× spikes)
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={cfg.drift_shift}
              onChange={(e) => setCfg({ ...cfg, drift_shift: e.target.checked })}
            />
            Distribution drift shift
          </label>
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-3">
          <Button
            size="lg"
            disabled={locked}
            loading={startMutation.isPending}
            onClick={() => startMutation.mutate(cfg)}
          >
            <Play className="h-4 w-4" />
            Start Simulator
          </Button>
          <Button
            size="lg"
            variant="secondary"
            disabled={locked || !sim?.running}
            onClick={() => pauseMutation.mutate()}
          >
            <Pause className="h-4 w-4" />
            {sim?.paused ? "Resume" : "Pause"}
          </Button>
          <Button
            size="lg"
            variant="destructive"
            disabled={locked || !sim?.running}
            onClick={() => setConfirmStop(true)}
          >
            <Square className="h-4 w-4" />
            Stop
          </Button>
          <Button
            size="lg"
            variant="secondary"
            disabled={locked}
            loading={settleMutation.isPending}
            onClick={() => settleMutation.mutate()}
          >
            <Sparkles className="h-4 w-4" />
            Generate settlement &amp; reconcile
          </Button>
        </div>
      </Card>

      <ConfirmDialog
        open={confirmStop}
        title="Stop traffic simulator?"
        description="Stops sending new synthetic events and resets runtime chaos rates back to zero."
        confirmLabel="Stop simulator"
        destructive
        loading={stopMutation.isPending}
        onConfirm={() => stopMutation.mutate()}
        onCancel={() => setConfirmStop(false)}
      />
    </div>
  );
}

function SliderControl({
  label,
  value,
  min,
  max,
  step,
  display,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  display: string;
  onChange: (v: number) => void;
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-xs">
        <span className="font-medium text-muted">{label}</span>
        <span className="font-semibold tabular-nums text-text">{display}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-primary cursor-pointer"
      />
    </div>
  );
}
