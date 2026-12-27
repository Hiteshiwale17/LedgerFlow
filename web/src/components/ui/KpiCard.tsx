import React from "react";
import { ResponsiveContainer, LineChart, Line } from "recharts";
import { Card, Skeleton } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export function KpiCard({
  label,
  value,
  sublabel,
  tone = "default",
  sparkData,
  loading = false,
  icon: Icon,
}: {
  label: string;
  value: string;
  sublabel?: string;
  tone?: "default" | "success" | "warning" | "danger" | "info" | "primary";
  sparkData?: number[];
  loading?: boolean;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  const strokeColor: Record<string, string> = {
    default: "var(--primary)",
    primary: "var(--primary)",
    success: "var(--success)",
    warning: "var(--warning)",
    danger: "var(--danger)",
    info: "var(--info)",
  };
  const textTone: Record<string, string> = {
    default: "text-text",
    primary: "text-primary",
    success: "text-success",
    warning: "text-warning",
    danger: "text-danger",
    info: "text-info",
  };

  if (loading) {
    return (
      <Card className="p-4">
        <Skeleton className="h-3 w-24" />
        <Skeleton className="mt-3 h-7 w-28" />
        <Skeleton className="mt-2 h-3 w-20" />
      </Card>
    );
  }

  return (
    <Card className="flex flex-col justify-between p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted">{label}</span>
        {Icon && <Icon className={cn("h-4 w-4", textTone[tone])} />}
      </div>
      <div className="mt-2 flex items-end justify-between gap-2">
        <div>
          <div className={cn("text-2xl font-semibold tracking-tight tabular-nums", textTone[tone])}>
            {value}
          </div>
          {sublabel && <div className="mt-0.5 text-[11px] text-muted">{sublabel}</div>}
        </div>
        {sparkData && sparkData.length > 1 && (
          <div className="h-9 w-20 shrink-0">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={sparkData.map((v, i) => ({ i, v }))}>
                <Line
                  type="monotone"
                  dataKey="v"
                  stroke={strokeColor[tone]}
                  strokeWidth={1.75}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </Card>
  );
}
