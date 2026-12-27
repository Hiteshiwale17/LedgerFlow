import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  useReactTable,
  getCoreRowModel,
  flexRender,
  createColumnHelper,
} from "@tanstack/react-table";
import { Download, Search, ArrowRight, RefreshCw, Columns3 } from "lucide-react";
import { api, type EventItem } from "@/lib/api";
import { Card, Button, Input, Select, Drawer, Skeleton, EmptyState } from "@/components/ui/primitives";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { JsonViewer, Timeline } from "@/components/ui/JsonAndTimeline";
import { formatInr, formatDuration, timeAgo } from "@/lib/utils";

const columnHelper = createColumnHelper<EventItem>();

export function EventsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [statusFilter, setStatusFilter] = useState(searchParams.get("status") || "");
  const [typeFilter, setTypeFilter] = useState(searchParams.get("event_type") || "");
  const [search, setSearch] = useState(searchParams.get("search") || "");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [colMenuOpen, setColMenuOpen] = useState(false);
  const [columnVisibility, setColumnVisibility] = useState<Record<string, boolean>>({});
  const [cursor, setCursor] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const queryParams = useMemo(() => {
    const p = new URLSearchParams();
    p.set("limit", "40");
    if (statusFilter) p.set("status", statusFilter);
    if (typeFilter) p.set("event_type", typeFilter);
    if (search.trim()) p.set("search", search.trim());
    if (dateFrom) p.set("date_from", new Date(dateFrom).toISOString());
    if (dateTo) p.set("date_to", new Date(dateTo).toISOString());
    if (cursor) p.set("cursor", cursor);
    return p;
  }, [statusFilter, typeFilter, search, dateFrom, dateTo, cursor]);

  const eventsQuery = useQuery({
    queryKey: ["events", queryParams.toString()],
    queryFn: () => api.listEvents(queryParams),
    refetchInterval: 5000,
  });

  const detailQuery = useQuery({
    queryKey: ["event-detail", selectedId],
    queryFn: () => api.getEventDetail(selectedId!),
    enabled: Boolean(selectedId),
  });

  const columns = useMemo(
    () => [
      columnHelper.accessor("idempotency_key", {
        header: "Idempotency Key",
        cell: (info) => (
          <div className="font-mono text-xs text-text truncate max-w-[160px]" title={info.getValue()}>
            {info.getValue()}
          </div>
        ),
      }),
      columnHelper.accessor("event_type", {
        header: "Type",
        cell: (info) => <span className="text-xs font-medium text-muted">{info.getValue()}</span>,
      }),
      columnHelper.display({
        id: "parties",
        header: "Payer → Payee",
        cell: ({ row }) => (
          <div className="flex items-center gap-1.5 text-xs">
            <span className="truncate max-w-[130px] text-text">{row.original.payer_account}</span>
            <ArrowRight className="h-3 w-3 shrink-0 text-muted" />
            <span className="truncate max-w-[130px] text-muted">{row.original.payee_account}</span>
          </div>
        ),
      }),
      columnHelper.accessor("amount_minor", {
        header: "Amount",
        cell: (info) => (
          <span className="font-semibold tabular-nums text-text">{formatInr(info.getValue())}</span>
        ),
      }),
      columnHelper.accessor("status", {
        header: "Status",
        cell: (info) => <StatusBadge status={info.getValue()} />,
      }),
      columnHelper.accessor("attempts", {
        header: "Attempts",
        cell: (info) => <span className="tabular-nums text-xs text-muted">{info.getValue()}</span>,
      }),
      columnHelper.accessor("received_at", {
        header: "Received",
        cell: (info) => (
          <span className="text-xs text-muted tabular-nums" title={info.getValue()}>
            {timeAgo(info.getValue())}
          </span>
        ),
      }),
      columnHelper.accessor("latency_ms", {
        header: "Latency",
        cell: (info) => (
          <span className="text-xs text-muted tabular-nums">{formatDuration(info.getValue())}</span>
        ),
      }),
    ],
    [],
  );

  const table = useReactTable({
    data: eventsQuery.data?.items ?? [],
    columns,
    state: { columnVisibility },
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
  });

  const exportCsv = () => {
    const rows = eventsQuery.data?.items ?? [];
    if (!rows.length) return;
    const header = "id,idempotency_key,type,payer,payee,amount_minor,status,attempts,received_at,latency_ms";
    const body = rows.map((r) =>
      [r.id, r.idempotency_key, r.event_type, r.payer_account, r.payee_account, r.amount_minor, r.status, r.attempts, r.received_at, r.latency_ms ?? ""].join(","),
    );
    const blob = new Blob([[header, ...body].join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ledgerflow-events.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" />
          <Input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setCursor(null);
              const next = new URLSearchParams(searchParams);
              if (e.target.value) next.set("search", e.target.value);
              else next.delete("search");
              setSearchParams(next, { replace: true });
            }}
            placeholder="Search by UUID, key, payer, payee..."
            className="pl-8"
          />
        </div>
        <Select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setCursor(null);
          }}
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          <option value="RECEIVED">Received</option>
          <option value="PROCESSING">Processing</option>
          <option value="POSTED">Posted</option>
          <option value="DLQ">DLQ</option>
        </Select>
        <Select
          value={typeFilter}
          onChange={(e) => {
            setTypeFilter(e.target.value);
            setCursor(null);
          }}
          aria-label="Filter by type"
        >
          <option value="">All types</option>
          <option value="PAYMENT">Payment</option>
          <option value="REFUND">Refund</option>
          <option value="REVERSAL">Reversal</option>
        </Select>
        <Input
          type="datetime-local"
          value={dateFrom}
          onChange={(e) => {
            setDateFrom(e.target.value);
            setCursor(null);
          }}
          className="w-44 text-xs"
          aria-label="Filter from date"
        />
        <Input
          type="datetime-local"
          value={dateTo}
          onChange={(e) => {
            setDateTo(e.target.value);
            setCursor(null);
          }}
          className="w-44 text-xs"
          aria-label="Filter to date"
        />
        <div className="relative">
          <Button variant="secondary" size="sm" onClick={() => setColMenuOpen((v) => !v)}>
            <Columns3 className="h-3.5 w-3.5" />
            Columns
          </Button>
          {colMenuOpen && (
            <div className="absolute right-0 z-20 mt-1 w-44 rounded-lg border border-border bg-surface p-2 shadow-lg text-xs space-y-1">
              {table.getAllLeafColumns().map((col) => (
                <label key={col.id} className="flex items-center gap-2 px-1 py-1 cursor-pointer hover:bg-surface-2 rounded">
                  <input
                    type="checkbox"
                    checked={col.getIsVisible()}
                    onChange={col.getToggleVisibilityHandler()}
                  />
                  <span>{typeof col.columnDef.header === "string" ? col.columnDef.header : col.id}</span>
                </label>
              ))}
            </div>
          )}
        </div>
        <Button variant="secondary" size="sm" onClick={() => eventsQuery.refetch()}>
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
        <Button variant="secondary" size="sm" onClick={exportCsv}>
          <Download className="h-3.5 w-3.5" />
          Export CSV
        </Button>
      </Card>

      <Card className="overflow-hidden">
        {eventsQuery.isLoading ? (
          <div className="space-y-2 p-6">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : !(eventsQuery.data?.items.length) ? (
          <div className="p-6">
            <EmptyState
              title="No matching events"
              description="Try clearing filters or start the Simulator to generate live UPI-style payment events."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead className="sticky top-0 bg-surface-2 text-[11px] font-semibold uppercase tracking-wide text-muted">
                {table.getHeaderGroups().map((hg) => (
                  <tr key={hg.id}>
                    {hg.headers.map((header) => (
                      <th key={header.id} className="px-4 py-3 whitespace-nowrap">
                        {flexRender(header.column.columnDef.header, header.getContext())}
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
              <tbody className="divide-y divide-border text-sm">
                {table.getRowModel().rows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => setSelectedId(row.original.id)}
                    className="cursor-pointer transition-colors hover:bg-surface-2/60"
                  >
                    {row.getVisibleCells().map((cell) => (
                      <td key={cell.id} className="px-4 py-3 whitespace-nowrap">
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-center justify-between border-t border-border px-4 py-3 text-xs text-muted">
          <span>Showing {eventsQuery.data?.items.length ?? 0} events</span>
          <div className="flex gap-2">
            {cursor && (
              <Button variant="secondary" size="sm" onClick={() => setCursor(null)}>
                First page
              </Button>
            )}
            {eventsQuery.data?.has_more && eventsQuery.data.next_cursor && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setCursor(eventsQuery.data!.next_cursor)}
              >
                Next page
              </Button>
            )}
          </div>
        </div>
      </Card>

      {/* Event Detail Drawer */}
      <Drawer
        open={Boolean(selectedId)}
        title={detailQuery.data?.event.idempotency_key || "Event Details"}
        subtitle={selectedId || undefined}
        onClose={() => setSelectedId(null)}
      >
        {detailQuery.isLoading ? (
          <div className="space-y-4">
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-40 w-full" />
          </div>
        ) : detailQuery.data ? (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-3 rounded-xl border border-border bg-surface-2/50 p-4 text-xs">
              <div>
                <div className="text-muted">Amount</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums">
                  {formatInr(detailQuery.data.event.amount_minor)}
                </div>
              </div>
              <div>
                <div className="text-muted">Status</div>
                <div className="mt-1">
                  <StatusBadge status={detailQuery.data.event.status} />
                </div>
              </div>
              <div>
                <div className="text-muted">Payer</div>
                <div className="mt-0.5 font-mono">{detailQuery.data.event.payer_account}</div>
              </div>
              <div>
                <div className="text-muted">Payee</div>
                <div className="mt-0.5 font-mono">{detailQuery.data.event.payee_account}</div>
              </div>
            </div>

            {detailQuery.data.event.last_error && (
              <div className="rounded-lg border border-danger/30 bg-danger/10 p-3 text-xs text-danger">
                <strong>Last error:</strong> {detailQuery.data.event.last_error}
              </div>
            )}

            <div>
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
                State Transition Timeline
              </h3>
              <Timeline items={detailQuery.data.transitions} />
            </div>

            <div>
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
                Double-Entry Ledger Entries
              </h3>
              {detailQuery.data.ledger_entries.length ? (
                <div className="overflow-hidden rounded-lg border border-border">
                  <table className="w-full text-xs">
                    <thead className="bg-surface-2 text-muted">
                      <tr>
                        <th className="px-3 py-2 text-left">Direction</th>
                        <th className="px-3 py-2 text-left">Account</th>
                        <th className="px-3 py-2 text-right">Amount</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {detailQuery.data.ledger_entries.map((le) => (
                        <tr key={le.id}>
                          <td className="px-3 py-2 font-semibold">{le.direction}</td>
                          <td className="px-3 py-2 font-mono">{le.account}</td>
                          <td className="px-3 py-2 text-right tabular-nums font-medium">
                            {formatInr(le.amount_minor)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-xs text-muted">No ledger entries posted yet.</p>
              )}
            </div>

            <JsonViewer data={detailQuery.data.event.payload} />
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
