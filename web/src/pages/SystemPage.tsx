import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Server, CheckCircle2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { Card, Skeleton, EmptyState } from "@/components/ui/primitives";
import { timeAgo } from "@/lib/utils";

export function SystemPage() {
  const query = useQuery({
    queryKey: ["system-info"],
    queryFn: api.getSystemInfo,
    refetchInterval: 5000,
  });

  if (query.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const info = query.data;
  if (!info) return null;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <Card className="p-4">
          <div className="text-xs text-muted">Build Version</div>
          <div className="mt-1 text-lg font-semibold font-mono">{info.version}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted">Migration Revision</div>
          <div className="mt-1 text-lg font-semibold font-mono">{info.migration_version}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted">Worker Mode</div>
          <div className="mt-1 text-lg font-semibold">{info.worker_embedded ? "Embedded" : "Standalone"}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted">Admin Protection</div>
          <div className="mt-1 text-lg font-semibold">{info.admin_key_required ? "Locked (Key)" : "Open (Dev)"}</div>
        </Card>
      </div>

      <Card className="p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Server className="h-4 w-4 text-primary" />
            Worker Heartbeats
          </h3>
          <div className="flex gap-3 text-xs">
            <a href="/docs" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
              OpenAPI Docs <ExternalLink className="h-3 w-3" />
            </a>
            <a href="/metrics" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
              Prometheus <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>
        {!info.workers.length ? (
          <EmptyState
            title="No worker heartbeats yet"
            description="Start a worker with 'ledgerflow worker run' or enable WORKER_EMBEDDED=true."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-surface-2 text-[11px] uppercase text-muted">
                <tr>
                  <th className="px-4 py-2.5">Worker ID</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">PID</th>
                  <th className="px-4 py-2.5 text-right">Processed</th>
                  <th className="px-4 py-2.5">Last Seen</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {info.workers.map((w) => (
                  <tr key={w.worker_id}>
                    <td className="px-4 py-2.5 font-mono">{w.worker_id}</td>
                    <td className="px-4 py-2.5">
                      {w.alive ? (
                        <span className="inline-flex items-center gap-1 text-success font-medium">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Alive
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-muted font-medium">
                          <XCircle className="h-3.5 w-3.5" /> Stale
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums">{w.pid}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-medium">{w.processed_count}</td>
                    <td className="px-4 py-2.5 text-muted">{timeAgo(w.last_seen)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card className="p-5">
        <h3 className="mb-3 text-sm font-semibold">Runtime Configuration (read-only)</h3>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3 text-xs">
          {Object.entries(info.config).map(([k, v]) => (
            <div key={k} className="flex items-center justify-between rounded-lg border border-border bg-surface-2/40 px-3 py-2">
              <span className="font-mono text-muted">{k}</span>
              <span className="font-semibold tabular-nums text-text">{String(v)}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
