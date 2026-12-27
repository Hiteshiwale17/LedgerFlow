import React from "react";
import { NavLink, Outlet, useNavigate, useLocation } from "react-router-dom";
import {
  LayoutDashboard,
  ListOrdered,
  AlertOctagon,
  GitCompare,
  ShieldAlert,
  Activity,
  Play,
  Server,
  Sun,
  Moon,
  Monitor,
  Lock,
  Unlock,
  Menu,
  Search,
  Layers,
  X,
} from "lucide-react";
import { useUiStore } from "@/store/uiStore";
import { useLiveStream } from "@/hooks/useLiveStream";
import { Button, Card, Input } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";
import { useState } from "react";

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/events", label: "Events", icon: ListOrdered },
  { to: "/dlq", label: "Dead-Letter Queue", icon: AlertOctagon },
  { to: "/reconciliation", label: "Reconciliation", icon: GitCompare },
  { to: "/anomalies", label: "Anomalies", icon: ShieldAlert },
  { to: "/drift", label: "Drift", icon: Activity },
  { to: "/simulator", label: "Simulator", icon: Play },
  { to: "/system", label: "System", icon: Server },
];

const TITLES: Record<string, string> = {
  "/": "Dashboard",
  "/events": "Events",
  "/dlq": "Dead-Letter Queue",
  "/reconciliation": "Reconciliation",
  "/anomalies": "Anomaly Detection",
  "/drift": "Data Drift (PSI)",
  "/simulator": "Traffic Simulator",
  "/system": "System Health & Config",
};

export function Layout() {
  const { theme, cycleTheme, adminKey, setAdminKey, sidebarOpen, setSidebarOpen, globalSearch, setGlobalSearch } =
    useUiStore();
  const { status: liveStatus, data: liveData } = useLiveStream();
  const [keyModalOpen, setKeyModalOpen] = useState(false);
  const [draftKey, setDraftKey] = useState(adminKey);
  const navigate = useNavigate();
  const location = useLocation();

  const pageTitle = TITLES[location.pathname] || (location.pathname.startsWith("/reconciliation") ? "Reconciliation" : "LedgerFlow");
  const ThemeIcon = theme === "light" ? Sun : theme === "dark" ? Moon : Monitor;

  const handleGlobalSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (globalSearch.trim()) {
      navigate(`/events?search=${encodeURIComponent(globalSearch.trim())}`);
    }
  };

  return (
    <div className="flex min-h-screen bg-bg text-text">
      {/* Mobile backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-60 shrink-0 flex-col border-r border-border bg-surface transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:overflow-y-auto lg:translate-x-0",
          sidebarOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-16 items-center justify-between border-b border-border px-5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-white shadow-sm">
              <Layers className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-text">LedgerFlow</div>
              <div className="text-[10px] font-medium text-muted">Payment &amp; Recon Engine</div>
            </div>
          </div>
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setSidebarOpen(false)} aria-label="Close navigation">
            <X className="h-4 w-4" />
          </Button>
        </div>

        <nav className="flex-1 space-y-1 p-3" aria-label="Main navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150",
                  isActive
                    ? "bg-primary/10 text-primary"
                    : "text-muted hover:bg-surface-2 hover:text-text",
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-border p-4">
          <div className="rounded-lg bg-surface-2 p-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-medium text-muted">Ledger Integrity</span>
              <span className={cn("font-semibold", liveData?.overview.ledger_balanced === false ? "text-danger" : "text-success")}>
                {liveData?.overview.ledger_balanced === false ? "UNBALANCED" : "Balanced"}
              </span>
            </div>
            <p className="mt-1 text-[11px] text-muted">
              Append-only double-entry enforced by PostgreSQL trigger.
            </p>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-3 border-b border-border bg-surface/90 px-4 backdrop-blur lg:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <Button
              variant="ghost"
              size="icon"
              className="lg:hidden"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </Button>
            <h1 className="truncate text-lg font-semibold tracking-tight text-text">{pageTitle}</h1>
          </div>

          <form onSubmit={handleGlobalSearch} className="hidden md:flex items-center max-w-xs flex-1">
            <div className="relative w-full">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" />
              <Input
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="Search event ID or key..."
                className="pl-8 h-9 text-xs"
                aria-label="Global search events"
              />
            </div>
          </form>

          <div className="flex items-center gap-2">
            {/* Live SSE indicator */}
            <div
              className={cn(
                "flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
                liveStatus === "live"
                  ? "border-success/25 bg-success/10 text-success"
                  : "border-warning/25 bg-warning/10 text-warning",
              )}
            >
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  liveStatus === "live" ? "bg-success animate-pulse" : "bg-warning",
                )}
              />
              <span className="hidden sm:inline">{liveStatus === "live" ? "Live" : "Reconnecting"}</span>
            </div>

            {/* Admin Key */}
            <Button
              variant="ghost"
              size="icon"
              onClick={() => {
                setDraftKey(adminKey);
                setKeyModalOpen(true);
              }}
              title={adminKey ? "Admin key set (click to edit)" : "Set X-Admin-Key for protected actions"}
              aria-label="Admin key settings"
            >
              {adminKey ? <Unlock className="h-4 w-4 text-success" /> : <Lock className="h-4 w-4 text-muted" />}
            </Button>

            {/* Theme toggle */}
            <Button
              variant="ghost"
              size="icon"
              onClick={cycleTheme}
              title={`Theme: ${theme} (click to cycle)`}
              aria-label={`Switch theme (current: ${theme})`}
            >
              <ThemeIcon className="h-4 w-4" />
            </Button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1400px] flex-1 p-4 lg:p-6">
          <Outlet context={{ liveData, liveStatus }} />
        </main>
      </div>

      {/* Admin key dialog */}
      {keyModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <Card className="w-full max-w-sm p-6 shadow-xl">
            <h2 className="text-base font-semibold">Admin Access Key</h2>
            <p className="mt-1 text-xs text-muted">
              Stored only in sessionStorage for this tab. Required when the server sets ADMIN_KEY.
            </p>
            <Input
              type="password"
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
              placeholder="Enter X-Admin-Key"
              className="mt-4"
            />
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setKeyModalOpen(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setAdminKey(draftKey.trim());
                  setKeyModalOpen(false);
                }}
              >
                Save Key
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
