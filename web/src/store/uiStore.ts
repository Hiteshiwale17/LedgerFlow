import { create } from "zustand";

type ThemePref = "light" | "dark" | "system";

interface UiState {
  theme: ThemePref;
  setTheme: (theme: ThemePref) => void;
  cycleTheme: () => void;
  adminKey: string;
  setAdminKey: (key: string) => void;
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
  globalSearch: string;
  setGlobalSearch: (q: string) => void;
}

function applyTheme(theme: ThemePref) {
  if (typeof document === "undefined") return;
  const prefersDark =
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  const isDark = theme === "dark" || (theme === "system" && prefersDark);
  document.documentElement.classList.toggle("dark", isDark);
}

function readStoredTheme(): ThemePref {
  try {
    const val = localStorage.getItem("ledgerflow-theme");
    if (val === "light" || val === "dark" || val === "system") return val;
  } catch {
    // ignore storage errors
  }
  return "system";
}

function readStoredAdminKey(): string {
  try {
    return sessionStorage.getItem("ledgerflow-admin-key") || "";
  } catch {
    return "";
  }
}

export const useUiStore = create<UiState>((set, get) => ({
  theme: readStoredTheme(),
  setTheme: (theme) => {
    try {
      localStorage.setItem("ledgerflow-theme", theme);
    } catch {
      // ignore
    }
    applyTheme(theme);
    set({ theme });
  },
  cycleTheme: () => {
    const order: ThemePref[] = ["light", "dark", "system"];
    const next = order[(order.indexOf(get().theme) + 1) % order.length];
    get().setTheme(next);
  },
  adminKey: readStoredAdminKey(),
  setAdminKey: (adminKey) => {
    try {
      if (adminKey) sessionStorage.setItem("ledgerflow-admin-key", adminKey);
      else sessionStorage.removeItem("ledgerflow-admin-key");
    } catch {
      // ignore
    }
    set({ adminKey });
  },
  sidebarOpen: false,
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  globalSearch: "",
  setGlobalSearch: (globalSearch) => set({ globalSearch }),
}));
