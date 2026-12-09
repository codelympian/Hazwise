import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Overview } from "@/lib/overview";

import { OverviewView } from "./overview-view";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const state = vi.hoisted(() => ({ overview: {} as Record<string, unknown>, role: "engineer" }));

vi.mock("@/lib/overview", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/overview")>();
  return { ...actual, useOverview: () => state.overview };
});

vi.mock("@/lib/session", () => ({
  useSession: () => ({ data: { user: { role: state.role } } }),
}));

const DATA: Overview = {
  documents: { uploaded: 0, processing: 0, ready: 78, failed: 1, total: 79 },
  incidents_total: 90,
  recent_incidents: [
    {
      id: "i1",
      incident_ref: "IR-0090",
      title: "Dropped spanner from scaffold",
      incident_date: "2025-11-02",
      incident_type: "near_miss",
      site: "Kestrel Point",
      actual_severity: 1,
      potential_severity: 4,
      is_synthetic: true,
    },
    {
      id: "i2",
      incident_ref: null,
      title: "Undated hand injury",
      incident_date: null,
      incident_type: null,
      site: null,
      actual_severity: null,
      potential_severity: null,
      is_synthetic: false,
    },
  ],
  attention: [
    {
      id: "a1",
      title: "Hot work on tank T-4",
      site: "Kestrel Point",
      status: "in_review",
      highest_level: "Critical",
      critical: 2,
      high: 1,
      pending_count: 3,
      created_by: { id: "u1", full_name: "Ada Okafor" },
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
  attention_total: 7,
  can_review: false,
  awaiting_review: 0,
};

function loaded(data: Overview = DATA) {
  state.overview = { data, isPending: false, isError: false, refetch: vi.fn() };
}

beforeEach(() => {
  state.role = "engineer";
  loaded();
});

describe("what needs attention", () => {
  it("lists open assessments with their highest risk, counts and a link", () => {
    render(<OverviewView />);
    const section = screen.getByRole("region", { name: "Assessments needing attention" });
    const link = within(section).getByRole("link", { name: "Hot work on tank T-4" });
    expect(link).toHaveAttribute("href", "/jobs/a1");
    expect(within(section).getByText("Critical")).toBeVisible();
    expect(within(section).getByText("2 Critical, 1 High")).toBeVisible();
    expect(within(section).getByText("3 findings to review")).toBeVisible();
  });

  it("says when more need attention than are shown", () => {
    render(<OverviewView />);
    expect(screen.getByText("Showing 1 of 7.")).toBeVisible();
  });

  it("says plainly when nothing needs attention", () => {
    loaded({ ...DATA, attention: [], attention_total: 0 });
    render(<OverviewView />);
    expect(screen.getByText("No open assessment has a High or Critical finding.")).toBeVisible();
  });
});

describe("recent incidents", () => {
  it("links each incident and shows its date, severity and synthetic label", () => {
    render(<OverviewView />);
    const section = screen.getByRole("region", { name: "Recent incidents" });
    expect(within(section).getByRole("link", { name: "Dropped spanner from scaffold" })).toHaveAttribute("href", "/incidents/i1");
    expect(within(section).getByText("2025-11-02")).toBeVisible();
    expect(within(section).getByText("Severity 1 actual, 4 potential")).toBeVisible();
    expect(within(section).getAllByText("SYNTHETIC")).toHaveLength(1);
    expect(within(section).getByText("No date")).toBeVisible();
    expect(within(section).getByRole("link", { name: /Incident Library/ })).toHaveAttribute("href", "/incidents");
  });
});

describe("documents", () => {
  it("shows the counts by status and points to failures", () => {
    render(<OverviewView />);
    const tile = screen.getByRole("region", { name: "Documents" });
    expect(within(tile).getByText("79")).toBeVisible();
    expect(within(tile).getByText("78 ready")).toBeVisible();
    expect(within(tile).getByText("1 failed")).toBeVisible();
  });

  it("says documents are still processing, and that the page updates", () => {
    loaded({ ...DATA, documents: { uploaded: 2, processing: 1, ready: 78, failed: 0, total: 81 } });
    render(<OverviewView />);
    expect(screen.getByText("3 still processing. This page updates on its own.")).toBeVisible();
  });

  it("starts a new organisation at the upload step", () => {
    loaded({
      ...DATA,
      documents: { uploaded: 0, processing: 0, ready: 0, failed: 0, total: 0 },
      incidents_total: 0,
      recent_incidents: [],
      attention: [],
      attention_total: 0,
    });
    render(<OverviewView />);
    expect(screen.getByText("Start by uploading documents")).toBeVisible();
  });
});

describe("quick actions", () => {
  it("shows an engineer no review queue and no risk rules", () => {
    render(<OverviewView />);
    const nav = screen.getByRole("navigation", { name: "Quick actions" });
    expect(within(nav).queryByRole("link", { name: /Review assessments/ })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: /Manage risk rules/ })).not.toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: /New job risk analysis/ })).toHaveAttribute("href", "/jobs/new");
  });

  it("gives a reviewer the review queue with its count", () => {
    state.role = "reviewer";
    loaded({ ...DATA, can_review: true, awaiting_review: 1 });
    render(<OverviewView />);
    const link = within(screen.getByRole("navigation", { name: "Quick actions" })).getByRole("link", {
      name: /Review assessments/,
    });
    expect(link).toHaveAttribute("href", "/jobs?status=in_review");
    expect(link).toHaveTextContent("1 awaiting your review");
  });
});

describe("loading and errors", () => {
  it("offers a retry when loading fails", async () => {
    const refetch = vi.fn();
    state.overview = { data: undefined, isPending: false, isError: true, refetch };
    const user = userEvent.setup();
    render(<OverviewView />);
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("shows placeholders while loading", () => {
    state.overview = { data: undefined, isPending: true, isError: false, refetch: vi.fn() };
    render(<OverviewView />);
    expect(screen.getByRole("status", { name: "Loading the overview" })).toBeInTheDocument();
  });
});
