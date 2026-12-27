import React from "react";
import { Card, EmptyState, ErrorState, Skeleton } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export function ChartCard({
  title,
  subtitle,
  action,
  loading = false,
  error,
  empty = false,
  emptyText = "No data yet. Start the Simulator to generate live metrics.",
  className,
  children,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  loading?: boolean;
  error?: string | null;
  empty?: boolean;
  emptyText?: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Card className={cn("flex flex-col p-5", className)}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-text">{title}</h3>
          {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
        </div>
        {action}
      </div>
      <div className="flex-1 min-h-[220px]">
        {loading ? (
          <Skeleton className="h-[220px] w-full" />
        ) : error ? (
          <ErrorState message={error} />
        ) : empty ? (
          <EmptyState title="Waiting for data" description={emptyText} />
        ) : (
          children
        )}
      </div>
    </Card>
  );
}
