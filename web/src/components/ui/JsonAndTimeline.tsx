import { useState } from "react";
import { Copy, Check } from "lucide-react";
import { Button } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { timeAgo } from "@/lib/utils";

export function JsonViewer({ data }: { data: unknown }) {
  const [copied, setCopied] = useState(false);
  const text = JSON.stringify(data, null, 2);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="relative rounded-xl border border-border bg-surface-2">
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <span className="text-[11px] font-medium text-muted">Raw JSON payload</span>
        <Button variant="ghost" size="sm" onClick={handleCopy} className="h-7 px-2 text-xs">
          {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <pre className="max-h-64 overflow-auto p-3 text-xs leading-relaxed text-text font-mono">
        {text}
      </pre>
    </div>
  );
}

export function Timeline({
  items,
}: {
  items: Array<{
    id: number;
    from_status: string | null;
    to_status: string;
    reason: string | null;
    worker_id: string | null;
    at: string;
  }>;
}) {
  if (!items.length) {
    return <p className="text-xs text-muted">No state transitions recorded.</p>;
  }
  return (
    <ol className="relative space-y-4 border-l border-border pl-5">
      {items.map((item) => (
        <li key={item.id} className="relative">
          <span className="absolute -left-[25px] top-1 h-2.5 w-2.5 rounded-full border-2 border-surface bg-primary" />
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={item.to_status} />
            <span className="text-[11px] text-muted tabular-nums" title={item.at}>
              {timeAgo(item.at)}
            </span>
            {item.worker_id && (
              <span className="rounded bg-surface-2 px-1.5 py-0.5 text-[10px] font-mono text-muted">
                {item.worker_id}
              </span>
            )}
          </div>
          {item.reason && <p className="mt-1 text-xs text-muted break-words">{item.reason}</p>}
        </li>
      ))}
    </ol>
  );
}
