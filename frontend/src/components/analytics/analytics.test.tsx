import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { IncidentAnalytics } from "@/lib/analytics";

import { AnalyticsView } from "./analytics-view";

const nav = vi.hoisted(() => {
  let qs = "";
  const listeners = new Set<() => void>();
  return {
    get: () => qs,
    set(next: string) {
      qs = next;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
});

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    usePathname: () => "/analytics",
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(nav.subscribe, nav.get)),
    useRouter: () => ({ replace: (url: string) => nav.set(url.split("?")[1] ?? "") }),
  };
});

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const analytics = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
  calls: [] as { query: unknown; enabled: boolean }[],
}));

vi.mock("@/lib/analytics", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/analytics")>();
  return {
    ...actual,
    useIncidentAnalytics: (query: unknown, enabled = true) => {
      analytics.calls.push({ query, enabled });
      return analytics.state;
    },
  };
});

vi.mock("@/lib/incidents", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/incidents")>();
  return {
    ...actual,
    useIncidentFilters: () => ({
      data: { sites: [{ id: "0d5c80af-be90-49fb-9dc7-aad48fc2f11f", name: "Kestrel Point", count: 12 }] },
    }),
  };
});

// jsdom has no layout, so Recharts can't measure; the table view carries the numbers.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const DATA: IncidentAnalytics = {
  total: 12,
  synthetic: true,
  undated: 2,
  untyped: 1,
  unrated_actual: 1,
  unrated_potential: 0,
  distinct_factors: 3,
  over_time: [
    { quarter: "2024-Q1", start: "2024-01-01", count: 4 },
    { quarter: "2024-Q2", start: "2024-04-01", count: 0 },
    { quarter: "2024-Q3", start: "2024-07-01", count: 6 },
  ],
  by_type: [
    { incident_type: "near_miss", count: 7 },
    { incident_type: "injury", count: 4 },
    { incident_type: "fire", count: 0 },
  ],
  by_severity: [1, 2, 3, 4, 5].map((level) => ({ level, actual: 6 - level, potential: level })),
  top_factors: [
    { factor: "Time pressure", count: 5 },
    { factor: "Poor lighting", count: 3 },
    { factor: "Fatigue", count: 1 },
  ],
};

function loaded(data: IncidentAnalytics = DATA) {
  analytics.state = { data, isPending: false, isError: false, isPlaceholderData: false, refetch: vi.fn() };
}

function tableRows(region: HTMLElement) {
  return within(region)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
}

beforeEach(() => {
  nav.set("");
  analytics.calls.length = 0;
  loaded();
});

// These tests render all four Recharts charts. Alone, the first takes about 1.5 s (it pays
// for the first chart render) and the rest about 0.6 s; with the whole suite running in
// parallel on a 4-core laptop the first took 9 s, past the 5 s default. That is CPU
// contention, not a hang, so this block gets 15 s; a test that really hangs still fails.
describe("the charts' numbers", { timeout: 15_000 }, () => {
  // One test per chart, so each stays well inside the limit.
  it.each([
    [
      "Incidents per quarter",
      [
        ["Q1 2024", "4"],
        ["Q2 2024", "0"],
        ["Q3 2024", "6"],
      ],
    ],
    [
      "Incidents by type",
      [
        ["Near miss", "7"],
        ["Injury", "4"],
        ["Fire", "0"],
      ],
    ],
    [
      "Actual and potential severity",
      [1, 2, 3, 4, 5].map((level) => [String(level), String(6 - level), String(level)]),
    ],
    [
      "Top contributing factors",
      [
        ["Time pressure", "5"],
        ["Poor lighting", "3"],
        ["Fatigue", "1"],
      ],
    ],
  ])("shows every number of %s in its table", async (name, rows) => {
    const user = userEvent.setup();
    render(<AnalyticsView />);
    const region = screen.getByRole("region", { name });
    await user.click(within(region).getByRole("tab", { name: "Table" }));
    expect(tableRows(region)).toEqual(rows);
  });

  it("says what each chart leaves out, beside that chart", () => {
    render(<AnalyticsView />);
    expect(within(screen.getByRole("region", { name: "Incidents per quarter" })).getByText(/2 incidents have no date/)).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Incidents by type" })).getByText(/1 incident has no type/)).toBeVisible();
    expect(
      within(screen.getByRole("region", { name: "Actual and potential severity" })).getByText(
        "Not shown: 1 incident with no actual severity.",
      ),
    ).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Top contributing factors" })).getByText(/^All 3 factors\./)).toBeVisible();
  });

  it("labels every chart as synthetic data when it is, and not otherwise", () => {
    const { unmount } = render(<AnalyticsView />);
    expect(screen.getAllByText("SYNTHETIC DATA")).toHaveLength(4);
    unmount();

    loaded({ ...DATA, synthetic: false });
    render(<AnalyticsView />);
    expect(screen.queryByText("SYNTHETIC DATA")).not.toBeInTheDocument();
  });
});

describe("filters", () => {
  it("says an end date before the start date is wrong, and doesn't ask the server", () => {
    nav.set("date_from=2025-01-01&date_to=2024-01-01");
    render(<AnalyticsView />);
    expect(screen.getByRole("alert")).toHaveTextContent("The end date is before the start date.");
    expect(analytics.calls.at(-1)?.enabled).toBe(false);
  });

  it("sends the site and dates from the URL", () => {
    nav.set("site_id=0d5c80af-be90-49fb-9dc7-aad48fc2f11f&date_from=2024-01-01");
    render(<AnalyticsView />);
    expect(analytics.calls.at(-1)).toEqual({
      query: { site_id: "0d5c80af-be90-49fb-9dc7-aad48fc2f11f", date_from: "2024-01-01" },
      enabled: true,
    });
  });

  it("warns that undated incidents drop out while a date range is set", () => {
    nav.set("date_from=2024-01-01");
    render(<AnalyticsView />);
    expect(screen.getByText(/2 incidents have no date, so they're left out of every chart/)).toBeVisible();
  });
});

describe("loading, empty and error states", () => {
  it("points to Documents when there are no incidents at all", () => {
    loaded({ ...DATA, total: 0, undated: 0, over_time: [], by_type: [], top_factors: [], distinct_factors: 0 });
    render(<AnalyticsView />);
    expect(screen.getByText("No incidents to chart yet")).toBeVisible();
    expect(screen.getByRole("link", { name: "Go to Documents" })).toHaveAttribute("href", "/documents");
    expect(screen.queryByRole("region", { name: "Incidents by type" })).not.toBeInTheDocument();
  });

  it("offers to clear the filters when nothing matches them", async () => {
    nav.set("date_from=2030-01-01");
    loaded({ ...DATA, total: 0, undated: 0, over_time: [], by_type: [], top_factors: [], distinct_factors: 0 });
    const user = userEvent.setup();
    render(<AnalyticsView />);
    expect(screen.getByText("No incidents match these filters")).toBeVisible();
    await user.click(screen.getAllByRole("button", { name: "Clear filters" })[0]);
    expect(nav.get()).toBe("");
  });

  it("offers a retry when loading fails", async () => {
    const refetch = vi.fn();
    analytics.state = { data: undefined, isPending: false, isError: true, refetch };
    const user = userEvent.setup();
    render(<AnalyticsView />);
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("keeps the old charts, dimmed and marked busy, while new filters load", () => {
    analytics.state = { ...analytics.state, isPlaceholderData: true };
    render(<AnalyticsView />);
    expect(screen.getByTestId("analytics-charts")).toHaveAttribute("aria-busy", "true");
  });
});
