import {
  CheckCircle2,
  Clock,
  AlertTriangle,
  XCircle,
  Loader2,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import { cn } from "@/lib/utils";

type StatusKind =
  | "RECEIVED"
  | "PROCESSING"
  | "POSTED"
  | "DLQ"
  | "STABLE"
  | "WARNING"
  | "DRIFT"
  | "INSUFFICIENT_DATA"
  | "COMPLETED"
  | "RUNNING"
  | "FAILED"
  | "SUCCESS"
  | "ANOMALY"
  | "NORMAL"
  | "MISSING_IN_LEDGER"
  | "MISSING_IN_SETTLEMENT"
  | "AMOUNT_DIFF";

const CONFIG: Record<
  StatusKind,
  { label: string; className: string; icon: React.ComponentType<{ className?: string }> }
> = {
  RECEIVED: {
    label: "Received",
    className: "bg-info/10 text-info border-info/25",
    icon: Clock,
  },
  PROCESSING: {
    label: "Processing",
    className: "bg-warning/10 text-warning border-warning/25",
    icon: Loader2,
  },
  POSTED: {
    label: "Posted",
    className: "bg-success/10 text-success border-success/25",
    icon: CheckCircle2,
  },
  DLQ: {
    label: "DLQ",
    className: "bg-danger/10 text-danger border-danger/25",
    icon: XCircle,
  },
  STABLE: {
    label: "Stable",
    className: "bg-success/10 text-success border-success/25",
    icon: CheckCircle2,
  },
  WARNING: {
    label: "Warning",
    className: "bg-warning/10 text-warning border-warning/25",
    icon: AlertTriangle,
  },
  DRIFT: {
    label: "Drift",
    className: "bg-danger/10 text-danger border-danger/25",
    icon: TrendingUp,
  },
  INSUFFICIENT_DATA: {
    label: "Insufficient data",
    className: "bg-surface-2 text-muted border-border",
    icon: AlertTriangle,
  },
  COMPLETED: {
    label: "Completed",
    className: "bg-success/10 text-success border-success/25",
    icon: CheckCircle2,
  },
  RUNNING: {
    label: "Running",
    className: "bg-info/10 text-info border-info/25",
    icon: Loader2,
  },
  FAILED: {
    label: "Failed",
    className: "bg-danger/10 text-danger border-danger/25",
    icon: XCircle,
  },
  SUCCESS: {
    label: "Success",
    className: "bg-success/10 text-success border-success/25",
    icon: CheckCircle2,
  },
  ANOMALY: {
    label: "Suspicious",
    className: "bg-danger/10 text-danger border-danger/25",
    icon: ShieldAlert,
  },
  NORMAL: {
    label: "Normal",
    className: "bg-surface-2 text-muted border-border",
    icon: CheckCircle2,
  },
  MISSING_IN_LEDGER: {
    label: "Missing in ledger",
    className: "bg-warning/10 text-warning border-warning/25",
    icon: AlertTriangle,
  },
  MISSING_IN_SETTLEMENT: {
    label: "Missing in bank",
    className: "bg-info/10 text-info border-info/25",
    icon: Clock,
  },
  AMOUNT_DIFF: {
    label: "Amount diff",
    className: "bg-danger/10 text-danger border-danger/25",
    icon: AlertTriangle,
  },
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const cfg = CONFIG[status as StatusKind] ?? {
    label: status,
    className: "bg-surface-2 text-muted border-border",
    icon: Clock,
  };
  const Icon = cfg.icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap",
        cfg.className,
        className,
      )}
    >
      <Icon className={cn("h-3 w-3 shrink-0", (status === "PROCESSING" || status === "RUNNING") && "animate-spin")} />
      {cfg.label}
    </span>
  );
}
