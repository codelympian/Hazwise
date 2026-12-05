import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { IncidentDetail, SimilarIncidents } from "@/lib/incidents";

import { ConfidenceBadge, ReviewStatusBadge } from "./badges";
import { IncidentEditForm } from "./incident-edit-form";
import { IncidentFields } from "./incident-fields";
import { SimilarList } from "./similar-incidents";
import { SortableHead } from "./sortable-head";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const SITES = [
  { id: "s1", name: "Kestrel Bay Refinery (fictional)", count: 3 },
  { id: "s2", name: "Northmoor Gas Terminal (fictional)", count: 1 },
];

function incident(overrides: Partial<IncidentDetail> = {}): IncidentDetail {
  return {
    id: "i1",
    incident_ref: "IR-0030",
    title: "Fire during Hot work",
    summary: "Sparks ignited residue.",
    incident_date: "2024-03-01",
    site: "Kestrel Bay Refinery (fictional)",
    site_id: "s1",
    department: null,
    activity: "Hot work",
    equipment: null,
    incident_type: "fire",
    hazard_category: "Fire and explosion",
    actual_consequence: null,
    potential_consequence: null,
    actual_severity: 3,
    potential_severity: 5,
    contributing_factors: ["Time pressure"],
    root_cause: null,
    unsafe_conditions: [],
    unsafe_acts: [],
    lessons_learned: null,
    evidence: {
      potential_severity: {
        source: "report",
        confidence: "high",
        quote: "Potential severity: 5",
        chunk_id: "c7",
        page: 2,
        document_id: "d1",
      },
      activity: { source: "csv", confidence: "high", quote: "activity: Hot work", row: 12, column: "activity" },
      actual_severity: {
        source: "reviewer",
        original: 2,
        original_evidence: { source: "report", confidence: "medium", quote: "Severity 2 (minor)", page: 1, document_id: "d1", chunk_id: "c1" },
        corrected_by: "u1",
        corrected_at: "2026-12-05T11:00:00Z",
      },
      contributing_factors: {
        source: "report",
        confidence: "low",
        document_id: "d1",
        items: [{ value: "Time pressure", quote: null, confidence: "low" }],
      },
    },
    review_flags: [],
    review_status: "corrected",
    reviewed_by: { id: "u1", full_name: "Rita Reviewer" },
    reviewed_at: "2026-12-05T11:00:00Z",
    is_synthetic: true,
    created_at: "2026-12-05T10:00:00Z",
    updated_at: "2026-12-05T11:00:00.123456Z",
    sources: [],
    extractions: [],
    corrective_actions: [],
    history: [],
    ...overrides,
  };
}

function row(label: string): HTMLElement {
  const header = screen.getByRole("rowheader", { name: label });
  return header.closest("tr") as HTMLElement;
}

describe("IncidentFields", () => {
  it("shows each value with its confidence, quote and a link to the passage", () => {
    render(<IncidentFields incident={incident()} />);
    const severity = within(row("Potential severity"));
    expect(severity.getByText("5")).toBeInTheDocument();
    expect(severity.getByText("High")).toBeInTheDocument();
    expect(severity.getByText("“Potential severity: 5”")).toBeInTheDocument();
    expect(severity.getByRole("link", { name: /Report, page 2/ })).toHaveAttribute(
      "href",
      "/documents/d1/view?chunk=c7&page=2",
    );
  });

  it("names the log row for a CSV value", () => {
    render(<IncidentFields incident={incident()} />);
    expect(within(row("Activity")).getByText("Incident log, row 12 (activity)")).toBeInTheDocument();
  });

  it("keeps the extracted value visible next to a correction", () => {
    render(<IncidentFields incident={incident()} />);
    const corrected = within(row("Actual severity"));
    expect(corrected.getByText("3")).toBeInTheDocument();
    expect(corrected.getByText("Corrected")).toBeInTheDocument();
    expect(corrected.getByText(/Extracted value: 2/)).toBeInTheDocument();
    expect(corrected.getByText("“Severity 2 (minor)”")).toBeInTheDocument();
  });

  it("says when a value wasn't found, and never shows a blank", () => {
    render(<IncidentFields incident={incident()} />);
    expect(within(row("Equipment")).getByText("Not stated")).toBeInTheDocument();
    expect(within(row("Contributing factors")).getByText("Low")).toBeInTheDocument();
  });
});

describe("badges", () => {
  it("label confidence and review status in words, not colour alone", () => {
    render(
      <>
        <ConfidenceBadge confidence="medium" />
        <ReviewStatusBadge status="unreviewed" />
      </>,
    );
    expect(screen.getByText("Medium")).toHaveAttribute("title", expect.stringMatching(/inferred/i));
    expect(screen.getByText("Unreviewed")).toBeInTheDocument();
  });
});

describe("IncidentEditForm", () => {
  it("sends only the changed fields, the version seen and the reason", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<IncidentEditForm incident={incident()} sites={SITES} onSubmit={onSubmit} onCancel={() => {}} saving={false} />);

    await user.selectOptions(screen.getByLabelText("Potential severity"), "4");
    await user.selectOptions(screen.getByLabelText("Site"), "s2");
    // Paste rather than type: per-keystroke typing is slow in jsdom.
    await user.click(screen.getByLabelText("Equipment"));
    await user.paste("Vessel V-310");
    await user.click(screen.getByLabelText(/Reason/));
    await user.paste("Revision B");
    await user.click(screen.getByRole("button", { name: "Save corrections" }));

    expect(onSubmit).toHaveBeenCalledWith({
      expected_updated_at: "2026-12-05T11:00:00.123456Z",
      potential_severity: 4,
      site_id: "s2",
      equipment: "Vessel V-310",
      reason: "Revision B",
    });
  });

  it("doesn't submit when nothing changed, and says so", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<IncidentEditForm incident={incident()} sites={SITES} onSubmit={onSubmit} onCancel={() => {}} saving={false} />);
    await user.click(screen.getByRole("button", { name: "Save corrections" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/nothing has changed/i);
  });

  it("offers a written site that matched no site as its own choice", () => {
    render(
      <IncidentEditForm
        incident={incident({ site: "KBR plant", site_id: null })}
        sites={SITES}
        onSubmit={() => {}}
        onCancel={() => {}}
        saving={false}
      />,
    );
    expect(screen.getByLabelText("Site")).toHaveValue("");
    expect(screen.getByRole("option", { name: /KBR plant \(as written, no match\)/ })).toBeInTheDocument();
  });
});

describe("SimilarList", () => {
  const data: SimilarIncidents = {
    incident_id: "i1",
    statements: ["2 of 2 were during the same activity: Hot work"],
    matches: [
      {
        id: "i2",
        incident_ref: "IR-0016",
        title: "Fire during Hot work",
        incident_date: "2023-05-02",
        site: "Kestrel Bay Refinery (fictional)",
        activity: "Hot work",
        hazard_category: "Fire and explosion",
        incident_type: "fire",
        review_status: "verified",
        score: 0.72,
        components: { activity: 0.2, semantic: 0.37 },
        reasons: ["same activity: Hot work", "similar description"],
      },
    ],
  };

  it("links each match and explains why it matched", () => {
    render(<SimilarList data={data} />);
    expect(screen.getByRole("link", { name: /IR-0016/ })).toHaveAttribute("href", "/incidents/i2");
    expect(screen.getByText("same activity: Hot work")).toBeInTheDocument();
    expect(screen.getByText("72% match")).toBeInTheDocument();
    expect(screen.getByText("2 of 2 were during the same activity: Hot work")).toBeInTheDocument();
  });

  it("says plainly when nothing is similar", () => {
    render(<SimilarList data={{ incident_id: "i1", statements: [], matches: [] }} />);
    expect(screen.getByText(/No similar incidents/)).toBeInTheDocument();
  });
});

describe("SortableHead", () => {
  it("is a button that announces the current sort", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    render(
      <table>
        <thead>
          <tr>
            <SortableHead label="Date" column="incident_date" sort="incident_date" order="desc" onSort={onSort} />
            <SortableHead label="Severity" column="actual_severity" sort="incident_date" order="desc" onSort={onSort} />
          </tr>
        </thead>
      </table>,
    );
    expect(screen.getByRole("columnheader", { name: /Date/ })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByRole("columnheader", { name: /Severity/ })).toHaveAttribute("aria-sort", "none");
    await user.click(screen.getByRole("button", { name: /Date/ }));
    expect(onSort).toHaveBeenCalledWith("incident_date", "asc");
    await user.click(screen.getByRole("button", { name: /Severity/ }));
    expect(onSort).toHaveBeenCalledWith("actual_severity", "desc");
  });

  it("keeps a second-line hint in the button's name, as separate words", () => {
    render(
      <table>
        <thead>
          <tr>
            <SortableHead
              label="Severity"
              hint="actual / potential"
              column="potential_severity"
              sort="incident_date"
              order="desc"
              onSort={vi.fn()}
            />
          </tr>
        </thead>
      </table>,
    );
    expect(screen.getByRole("button", { name: "Severity actual / potential" })).toBeInTheDocument();
  });
});
