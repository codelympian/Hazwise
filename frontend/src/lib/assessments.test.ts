import { afterEach, describe, expect, it, vi } from "vitest";

import {
  activitiesBody,
  browserTimezone,
  eventLabel,
  type Assessment,
  editLineText,
  emptyLine,
  type Finding,
  fromLocalInput,
  type JobActivity,
  lineDraftsFrom,
  lineLabeller,
  lineProblems,
  matrixCounts,
  nextStep,
  runBlockers,
  stepFrom,
  toLocalInput,
  whyLines,
} from "./assessments";

function line(overrides: Partial<JobActivity> = {}): JobActivity {
  return {
    id: "l1",
    position: 0,
    raw_text: "Welding on tank roof",
    activity: { code: "hot_work", name: "Hot work" },
    mapping_method: "synonym",
    mapping_confirmed: true,
    candidates: [],
    zone: "Tank farm",
    start_time: null,
    end_time: null,
    notes: "",
    ...overrides,
  };
}

function finding(overrides: Partial<Finding> = {}): Finding {
  return {
    id: "f1",
    source: "rule",
    rule_code: "R-HW-FUEL-01",
    rule_version: 2,
    title: "Hot work near fuel transfer",
    description: "Sparks can ignite vapour [E1].",
    citations: ["E1"],
    why_flagged: {},
    hazard: { code: "flammable_atmosphere", name: "Flammable atmosphere" },
    activity_ids: ["l1"],
    potential_consequences: "Fire",
    inherent: { severity: 5, likelihood: 3, score: 15, level: "High" },
    residual: null,
    residual_reason: null,
    suggested_controls: [],
    evidence_strength: "strong",
    confidence: "high",
    review_status: "pending",
    reviewed_by: null,
    reviewed_at: null,
    reviewer_note: null,
    evidence: [],
    ...overrides,
  };
}

describe("steps", () => {
  it("falls back to the first step for an unknown step in the URL", () => {
    expect(stepFrom("findings")).toBe("findings");
    expect(stepFrom("nonsense")).toBe("details");
    expect(stepFrom(null)).toBe("details");
  });

  it("opens an assessment where it needs attention", () => {
    expect(nextStep({ status: "draft", run_status: "idle", activities: [] })).toBe("activities");
    expect(nextStep({ status: "draft", run_status: "idle", activities: [line()] })).toBe("run");
    expect(nextStep({ status: "draft", run_status: "running", activities: [line()] })).toBe("run");
    expect(nextStep({ status: "draft", run_status: "done", activities: [line()] })).toBe("findings");
    expect(nextStep({ status: "in_review", run_status: "done", activities: [line()] })).toBe("review");
  });
});

describe("activity lines", () => {
  it("clears the mapping when the text changes, so the server maps the new words", () => {
    const [draft] = lineDraftsFrom([line()]);
    const edited = editLineText(draft, "Grinding near the pump");
    expect(edited.activity_code).toBeNull();
    expect(edited.confirmed).toBe(false);
  });

  it("keeps the mapping when only spacing changes", () => {
    const [draft] = lineDraftsFrom([line()]);
    const edited = editLineText(draft, "Welding on tank roof ");
    expect(edited.activity_code).toBe("hot_work");
    expect(edited.confirmed).toBe(true);
  });

  it("sends trimmed lines, drops blank ones, and never confirms a line without an activity", () => {
    const blank = emptyLine();
    const unmapped = { ...emptyLine(), raw_text: "  Scaffold check ", confirmed: true };
    const body = activitiesBody([blank, unmapped]);
    expect(body).toEqual([
      { raw_text: "Scaffold check", activity_code: null, confirmed: false, zone: null, start_time: null, end_time: null, notes: "" },
    ]);
  });

  it("round-trips a time window through the datetime-local value", () => {
    const iso = "2026-12-08T09:30:00.000Z";
    expect(fromLocalInput(toLocalInput(iso))).toBe(iso);
    expect(fromLocalInput("")).toBeNull();
  });

  it("flags an end time before the start time", () => {
    const bad = { ...emptyLine(), raw_text: "Lift", start_time: "2026-12-08T10:00", end_time: "2026-12-08T09:00" };
    const good = { ...bad, end_time: "2026-12-08T11:00" };
    expect(lineProblems([bad])).toEqual(["Line 1: the end time must be after the start time."]);
    expect(lineProblems([good])).toEqual([]);
  });
});

describe("run blockers", () => {
  const assessment = (activities: JobActivity[]) => ({ activities }) as Assessment;

  it("names the lines whose mapping isn't confirmed", () => {
    const lines = [line(), line({ id: "l2", position: 1, mapping_confirmed: false })];
    expect(runBlockers(assessment(lines))).toEqual(["Confirm the activity for line 2."]);
  });

  it("needs at least one confirmed activity", () => {
    expect(runBlockers(assessment([]))).toEqual(["Add the job's activities first."]);
    expect(runBlockers(assessment([line({ activity: null, mapping_confirmed: false })]))).toEqual([
      "At least one line needs an activity from the catalogue.",
    ]);
  });

  it("is empty when the job can run", () => {
    expect(runBlockers(assessment([line(), line({ id: "l2", activity: null, mapping_confirmed: false })]))).toEqual([]);
  });
});

describe("findings", () => {
  it("counts findings per matrix cell and keeps unscored ones apart", () => {
    const { cells, unscored } = matrixCounts([
      finding(),
      finding({ id: "f2" }),
      finding({ id: "f3", inherent: { severity: 2, likelihood: 2, score: 4, level: "Low" } }),
      finding({ id: "f4", source: "taxonomy", inherent: null }),
    ]);
    expect(cells.get("5-3")?.map((f) => f.id)).toEqual(["f1", "f2"]);
    expect(cells.get("2-2")?.map((f) => f.id)).toEqual(["f3"]);
    expect(unscored.map((f) => f.id)).toEqual(["f4"]);
  });

  it("explains a rule finding with each condition and the missing safeguard", () => {
    const f = finding({
      why_flagged: {
        rule: "R-HW-FUEL-01",
        pairs: [
          {
            anchor: "l1",
            partner: "l2",
            checks: [
              { condition: "same_zone", status: "met", detail: "both in 'Tank farm'" },
              { condition: "time_overlap", status: "assumed", detail: "no time window for line 2" },
            ],
          },
        ],
        missing_controls: ["gas_test_done"],
      },
    });
    const label = lineLabeller([line(), line({ id: "l2", position: 1, raw_text: "Fuel transfer" })]);
    expect(whyLines(f, label, (code) => (code === "gas_test_done" ? "Gas test done" : code))).toEqual([
      "Rule R-HW-FUEL-01 (version 2) fired.",
      "line 1 (Welding on tank roof) with line 2 (Fuel transfer): same zone met: both in 'Tank farm'; same time assumed: no time window for line 2.",
      "Safeguard check not confirmed: Gas test done.",
    ]);
  });

  it("says an AI-suggested finding came from the model", () => {
    const lines = whyLines(finding({ source: "ai_suggested" }), () => "", (c) => c);
    expect(lines[0]).toMatch(/Suggested by the AI model/);
  });
});

describe("audit trail", () => {
  const event = (action: string, changes: Record<string, unknown> = {}, finding_id: string | null = null) => ({
    action,
    actor: { id: "u2", full_name: "Ravi Menon (demo)" },
    finding_id,
    changes,
    created_at: "2026-12-08T09:00:00Z",
  });
  const titles = new Map([["f1", "Hot work near fuel transfer"]]);

  it("names a finding's review with the decision and the reason", () => {
    expect(
      eventLabel(event("assessment.finding_reviewed", { review_status: "rejected", reviewer_note: "Isolated" }, "f1"), titles),
    ).toBe("Rejected the finding “Hot work near fuel transfer”: Isolated");
  });

  it("says when a change cleared the findings", () => {
    expect(eventLabel(event("assessment.updated", { findings_cleared: true }), titles)).toBe(
      "Changed the job details (earlier findings cleared)",
    );
  });

  it("includes the sign-off note, and shows an unknown action as it is", () => {
    expect(eventLabel(event("assessment.signed_off", { note: "OK" }), titles)).toBe("Signed off: OK");
    expect(eventLabel(event("assessment.something_new"), titles)).toBe("assessment.something_new");
  });
});

describe("browserTimezone", () => {
  afterEach(() => vi.restoreAllMocks());

  function browserReports(timeZone: string | undefined) {
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
      ...new Intl.DateTimeFormat().resolvedOptions(),
      timeZone: timeZone as string,
    });
  }

  it("sends the zone the browser reports", () => {
    browserReports("Africa/Lagos");
    expect(browserTimezone()).toBe("Africa/Lagos");
  });

  // The API refuses names that aren't IANA zones; a browser that can't tell must still
  // be able to create an assessment, explained in UTC as before (ADR-070).
  it.each(["Etc/Unknown", "", undefined])("falls back to UTC when the browser can't tell (%j)", (reported) => {
    browserReports(reported);
    expect(browserTimezone()).toBe("UTC");
  });
});
