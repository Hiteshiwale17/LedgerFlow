import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RotateCcw, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { Card, Button, ConfirmDialog, EmptyState, Skeleton } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { timeAgo } from "@/lib/utils";

export function DlqPage() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmAll, setConfirmAll] = useState(false);

  const dlqQuery = useQuery({
    queryKey: ["dlq"],
    queryFn: () => api.listDlq(false),
    refetchInterval: 5000,
  });

  const replayMutation = useMutation({
    mutationFn: (payload: { event_ids?: string[]; replay_all?: boolean }) => api.replayDlq(payload),
    onSuccess: (res) => {
      toast.success(`Replayed ${res.replayed_count} event(s) back to RECEIVED`);
      setSelected(new Set());
      setConfirmAll(false);
      qc.invalidateQueries({ queryKey: ["dlq"] });
      qc.invalidateQueries({ queryKey: ["overview"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const items = dlqQuery.data?.items ?? [];
  const toggleOne = (eventId: string) => {
    const next = new Set(selected);
    if (next.has(eventId)) next.delete(eventId);
    else next.add(eventId);
    setSelected(next);
  };

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div>
          <h2 className="text-sm font-semibold">Dead-Letter Queue</h2>
          <p className="text-xs text-muted">
            {dlqQuery.data?.total ?? 0} unresolved item(s). Replay is idempotent and safe to run twice.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => dlqQuery.refetch()}>
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={!selected.size}
            loading={replayMutation.isPending}
            onClick={() => replayMutation.mutate({ event_ids: Array.from(selected) })}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Replay selected ({selected.size})
          </Button>
          <Button
            variant="destructive"
            size="sm"
            disabled={!items.length}
            onClick={() => setConfirmAll(true)}
          >
            Replay all
          </Button>
        </div>
      </Card>

      <Card className="overflow-hidden">
        {dlqQuery.isLoading ? (
          <div className="space-y-2 p-6">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : !items.length ? (
          <div className="p-6">
            <EmptyState
              title="Dead-letter queue is empty"
              description="No poison or retry-exhausted events right now. Try the Flaky Bank preset in the Simulator."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead className="bg-surface-2 text-[11px] font-semibold uppercase tracking-wide text-muted">
                <tr>
                  <th className="px-4 py-3 w-10">
                    <span className="sr-only">Select</span>
                  </th>
                  <th className="px-4 py-3">Event ID</th>
                  <th className="px-4 py-3">Error</th>
                  <th className="px-4 py-3">Attempts</th>
                  <th className="px-4 py-3">Replays</th>
                  <th className="px-4 py-3">Failed</th>
                  <th className="px-4 py-3">Replay Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((r) => (
                  <tr key={r.id} className="hover:bg-surface-2/50">
                    <td className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={selected.has(r.event_id)}
                        onChange={() => toggleOne(r.event_id)}
                        aria-label={`Select event ${r.event_id}`}
                      />
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">{r.event_id.slice(0, 12)}…</td>
                    <td className="px-4 py-3 text-xs text-danger max-w-md truncate" title={r.error}>
                      {r.error}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-xs">{r.attempts}</td>
                    <td className="px-4 py-3 tabular-nums text-xs">{r.replay_count}</td>
                    <td className="px-4 py-3 text-xs text-muted tabular-nums">{timeAgo(r.failed_at)}</td>
                    <td className="px-4 py-3">
                      {r.replay_result ? (
                        <StatusBadge status={r.replay_result} />
                      ) : r.replayed_at ? (
                        <StatusBadge status="RUNNING" />
                      ) : (
                        <span className="text-xs text-muted">Pending</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <ConfirmDialog
        open={confirmAll}
        title="Replay all DLQ events?"
        description="Selected events will reset to RECEIVED with attempts=0. Blocked accounts will fail again and re-enter DLQ safely."
        confirmLabel="Replay all"
        destructive
        loading={replayMutation.isPending}
        onConfirm={() => replayMutation.mutate({ replay_all: true })}
        onCancel={() => setConfirmAll(false)}
      />
    </div>
  );
}
