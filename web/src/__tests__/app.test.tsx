import { describe, it, expect, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { formatInr, formatDuration } from "@/lib/utils";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useUiStore } from "@/store/uiStore";

describe("formatInr", () => {
  it("formats paise with Indian digit grouping", () => {
    expect(formatInr(0)).toBe("₹0.00");
    expect(formatInr(50)).toBe("₹0.50");
    expect(formatInr(123450)).toBe("₹1,234.50");
    expect(formatInr(12345050)).toBe("₹1,23,450.50");
    expect(formatInr(-99900)).toBe("-₹999.00");
    expect(formatInr(null)).toBe("—");
  });
});

describe("formatDuration", () => {
  it("formats milliseconds and seconds cleanly", () => {
    expect(formatDuration(4.2)).toBe("4.2 ms");
    expect(formatDuration(145)).toBe("145 ms");
    expect(formatDuration(2450)).toBe("2.45 s");
  });
});

describe("StatusBadge", () => {
  it("renders both accessible icon and text label", () => {
    const { container } = render(<StatusBadge status="POSTED" />);
    expect(screen.getByText("Posted")).toBeInTheDocument();
    expect(container.querySelector("svg")).not.toBeNull();
  });
});

describe("Theme store", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it("persists dark theme preference and toggles class", () => {
    useUiStore.getState().setTheme("dark");
    expect(localStorage.getItem("ledgerflow-theme")).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    useUiStore.getState().setTheme("light");
    expect(localStorage.getItem("ledgerflow-theme")).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });
});
