import { describe, expect, it } from "vitest";

import {
  chartNotes,
  type IncidentAnalytics,
  queryFrom,
  quarterTick,
  rangeProblem,
  typeRows,
  wrapLabel,
} from "./analytics";

function analytics(overrides: Partial<IncidentAnalytics> = {}): IncidentAnalytics {
  return {
    total: 10,
    synthetic: true,
    undated: 0,
    untyped: 0,
    unrated_actual: 0,
    unrated_potential: 0,
    distinct_factors: 3,
    over_time: [],
    by_type: [],
    by_severity: [],
    top_factors: [],
    ...overrides,
  };
}

describe("filters in the URL", () => {
  it("keeps a site and dates, and drops anything malformed", () => {
    const site = "0d5c80af-be90-49fb-9dc7-aad48fc2f11f";
    expect(queryFrom(new URLSearchParams(`site_id=${site}&date_from=2024-01-01&date_to=2024-12-31`))).toEqual({
      site_id: site,
      date_from: "2024-01-01",
      date_to: "2024-12-31",
    });
    expect(queryFrom(new URLSearchParams("site_id=nope&date_from=01/02/2024&other=1"))).toEqual({});
  });

  it("refuses an end date before the start date", () => {
    expect(rangeProblem({ date_from: "2025-01-01", date_to: "2024-01-01" })).toBe(
      "The end date is before the start date.",
    );
    expect(rangeProblem({ date_from: "2024-01-01", date_to: "2024-01-01" })).toBeNull();
    expect(rangeProblem({ date_from: "2024-01-01" })).toBeNull();
  });
});

describe("chart labels", () => {
  it("shortens a quarter for the axis", () => {
    expect(quarterTick("2024-Q3")).toBe("Q3 ’24");
  });

  it("wraps a long axis label onto two lines and shortens the rest", () => {
    expect(wrapLabel("Time pressure", 22)).toEqual(["Time pressure"]);
    expect(wrapLabel("Inadequate supervision of contractor work", 22)).toEqual([
      "Inadequate supervision",
      "of contractor work",
    ]);
    expect(wrapLabel("Lack of isolation before maintenance on the conveyor", 22)).toEqual([
      "Lack of isolation",
      "before maintenance on…",
    ]);
    expect(wrapLabel("Overpressurisationfromblockedvent", 22)).toEqual(["Overpressurisationfro…"]);
  });

  it("names each incident type", () => {
    expect(typeRows(analytics({ by_type: [{ incident_type: "near_miss", count: 4 }] }))).toEqual([
      { label: "Near miss", count: 4 },
    ]);
  });
});

describe("what each chart leaves out", () => {
  it("says nothing when nothing is left out", () => {
    const notes = chartNotes(analytics(), false);
    expect(notes.page).toBeNull();
    expect([notes.overTime, notes.byType, notes.severity]).toEqual([null, null, null]);
  });

  it("puts undated incidents on no timeline, and out of every chart under a date range", () => {
    expect(chartNotes(analytics({ undated: 4 }), false).overTime).toBe(
      "4 incidents have no date, so they aren't on the timeline.",
    );
    const dated = chartNotes(analytics({ undated: 1 }), true);
    expect(dated.page).toBe("1 incident has no date, so it's left out of every chart while a date range is set.");
    expect(dated.overTime).toBeNull();
  });

  it("counts incidents without a type or a severity", () => {
    const notes = chartNotes(analytics({ untyped: 2, unrated_actual: 1, unrated_potential: 3 }), false);
    expect(notes.byType).toBe("2 incidents have no type and aren't shown.");
    expect(notes.severity).toBe("Not shown: 1 incident with no actual severity, 3 with no potential severity.");
  });

  it("says the factors are counted as written, and how many there are", () => {
    expect(chartNotes(analytics({ distinct_factors: 32 }), false).factors).toBe(
      "The 10 most named of 32 factors. Each bar counts the incidents that name it. Factors are counted as written, so similar wording shows as separate bars.",
    );
    expect(chartNotes(analytics({ distinct_factors: 3 }), false).factors).toMatch(/^All 3 factors\./);
  });
});
