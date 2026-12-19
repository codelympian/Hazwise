import { describe, expect, it } from "vitest";

import {
  canReview,
  correctionFrom,
  describeFlag,
  draftFrom,
  evidenceLocation,
  type IncidentDetail,
  extractionSummary,
  sourcePart,
} from "@/lib/incidents";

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
    equipment: "Vessel V-310",
    incident_type: "fire",
    hazard_category: "Fire and explosion",
    actual_consequence: null,
    potential_consequence: null,
    actual_severity: 2,
    potential_severity: 5,
    contributing_factors: ["Time pressure", "Permit issued without site visit"],
    root_cause: null,
    unsafe_conditions: [],
    unsafe_acts: [],
    lessons_learned: null,
    evidence: {},
    review_flags: [],
    review_status: "unreviewed",
    reviewed_by: null,
    reviewed_at: null,
    is_synthetic: true,
    created_at: "2026-12-05T10:00:00Z",
    updated_at: "2026-12-05T10:00:00.123456Z",
    sources: [],
    extractions: [],
    corrective_actions: [],
    history: [],
    ...overrides,
  };
}

describe("correctionFrom", () => {
  it("sends nothing but the version when nothing changed", () => {
    const current = incident();
    expect(correctionFrom(current, draftFrom(current))).toEqual({
      expected_updated_at: "2026-12-05T10:00:00.123456Z",
    });
  });

  it("sends only the fields the reviewer changed, typed for the API", () => {
    const current = incident();
    const draft = {
      ...draftFrom(current),
      actual_severity: "3",
      incident_date: "2024-03-02",
      summary: "  A larger fire.  ",
      reason: "Revision B",
    };
    expect(correctionFrom(current, draft)).toEqual({
      expected_updated_at: current.updated_at,
      actual_severity: 3,
      incident_date: "2024-03-02",
      summary: "A larger fire.",
      reason: "Revision B",
    });
  });

  it("clears a value with null and a list with an empty list", () => {
    const current = incident();
    const draft = { ...draftFrom(current), equipment: "  ", potential_severity: "", contributing_factors: "\n \n" };
    expect(correctionFrom(current, draft)).toEqual({
      expected_updated_at: current.updated_at,
      equipment: null,
      potential_severity: null,
      contributing_factors: [],
    });
  });

  it("reads lists one item per line and ignores blank lines and spacing", () => {
    const current = incident();
    const same = { ...draftFrom(current), contributing_factors: " Time pressure\n\nPermit issued without site visit \n" };
    expect(correctionFrom(current, same)).not.toHaveProperty("contributing_factors");
    const added = { ...draftFrom(current), contributing_factors: "Time pressure\nFatigue" };
    expect(correctionFrom(current, added).contributing_factors).toEqual(["Time pressure", "Fatigue"]);
  });

  it("changes the site by id and the type by value", () => {
    const current = incident();
    const draft = { ...draftFrom(current), site_id: "s2", incident_type: "injury" };
    expect(correctionFrom(current, draft)).toMatchObject({ site_id: "s2", incident_type: "injury" });
  });
});

describe("describeFlag", () => {
  it("explains a disagreement between sources in plain words", () => {
    expect(
      describeFlag({
        type: "source_conflict",
        field: "actual_severity",
        kept: { value: 2, source: "report" },
        other: { value: 3, source: "csv" },
      }),
    ).toBe("Sources disagree on actual severity: the report says 2, the incident log says 3.");
  });

  it("explains an unmatched site and a new source after review", () => {
    expect(describeFlag({ type: "unmatched_site", field: "site", value: "KBR plant" })).toBe(
      "The site “KBR plant” doesn't match any of your sites.",
    );
    expect(describeFlag({ type: "new_source_after_review", field: "incident_date", value: "2024-03-02" })).toBe(
      "A source added after review says incident date is 2024-03-02.",
    );
    expect(describeFlag({ type: "something_new", field: "x" })).toBe("Needs review: x.");
  });
});

describe("evidenceLocation", () => {
  it("names the page for a report and the row and column for the log", () => {
    expect(evidenceLocation({ source: "report", page: 3 })).toBe("Report, page 3");
    expect(evidenceLocation({ source: "report", page: null })).toBe("Report");
    expect(evidenceLocation({ source: "csv", row: 12, column: "severity" })).toBe("Incident log, row 12 (severity)");
    expect(evidenceLocation({ source: "reviewer" })).toBe("Corrected by a reviewer");
  });
});

describe("sourcePart", () => {
  it("calls a number a row in the incident log and a section in a report", () => {
    expect(sourcePart(12, true)).toBe("row 12");
    expect(sourcePart(3, false)).toBe("section 3");
    expect(sourcePart(null, false)).toBe("");
  });
});

describe("canReview", () => {
  it("lets reviewers and admins review, not engineers", () => {
    expect(canReview("reviewer")).toBe(true);
    expect(canReview("admin")).toBe(true);
    expect(canReview("engineer")).toBe(false);
    expect(canReview(undefined)).toBe(false);
  });
});

describe("extractionSummary", () => {
  const run = {
    provider: "anthropic",
    model: "claude-haiku-5-5",
    prompt_version: "extract-v3",
    attempts: 1,
    source_row: 3,
    cost_usd: 0.0012,
  };

  it("names the model, prompt, attempts, section and cost when the API sends them", () => {
    expect(extractionSummary(run)).toBe("claude-haiku-5-5, extract-v3, 1 attempt · section 3 · $0.0012");
  });

  it("says AI extraction when the model and prompt are left out (technical details off, ADR-090)", () => {
    expect(extractionSummary({ ...run, model: null, prompt_version: null, cost_usd: null, attempts: 2 })).toBe(
      "AI extraction, 2 attempts · section 3",
    );
  });

  it("names the incident-log row for a CSV import", () => {
    expect(extractionSummary({ ...run, provider: "csv", source_row: 12 })).toBe("imported from the incident log, row 12");
  });
});
