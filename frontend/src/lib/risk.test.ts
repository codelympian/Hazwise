import { describe, expect, it } from "vitest";

import {
  canEditRisk,
  describeWhen,
  emptyRuleDraft,
  hasRuleChanges,
  levelOf,
  type Matrix,
  matrixDraftFrom,
  matrixUpdateFrom,
  missingFields,
  namesFrom,
  previewCells,
  type Rule,
  ruleCreateFrom,
  ruleDraftFrom,
  ruleUpdateFrom,
  splitProblems,
  type Taxonomy,
} from "./risk";

const TAXONOMY: Taxonomy = {
  activities: [
    { code: "hot_work", name: "Hot work", description: "", synonyms: [], hazards: [] },
    { code: "fuel_transfer", name: "Fuel transfer", description: "", synonyms: [], hazards: [] },
    { code: "line_breaking", name: "Line breaking", description: "", synonyms: [], hazards: [] },
    { code: "confined_space_entry", name: "Confined-space entry", description: "", synonyms: [], hazards: [] },
  ],
  hazards: [{ code: "flammable_atmosphere", name: "Flammable atmosphere", description: "", synonyms: [] }],
  controls: [
    { code: "gas_test_done", name: "Gas test done", description: "" },
    { code: "fire_watch_assigned", name: "Fire watch assigned", description: "" },
  ],
};
const NAMES = namesFrom(TAXONOMY);

function rule(overrides: Partial<Rule> = {}): Rule {
  return {
    id: "r1",
    code: "R-HW-FUEL-01",
    name: "Hot work near fuel transfer",
    hazard: { code: "flammable_atmosphere", name: "Flammable atmosphere" },
    when: {
      activities_all: ["hot_work"],
      activities_any: ["fuel_transfer", "line_breaking"],
      any_other_activity: false,
      controls_missing_any: [],
      conditions: { same_zone: true, time_overlap: true },
    },
    base_severity: 5,
    base_likelihood: 3,
    base_score: 15,
    base_level: "High",
    rationale: "Sparks can ignite vapour.",
    suggested_controls: ["Gas monitoring", "Fire watch"],
    is_active: true,
    version: 3,
    updated_at: "2026-12-06T10:00:00Z",
    ...overrides,
  };
}

const BANDS: Matrix["bands"] = [
  { level: "Low", min: 1, max: 4 },
  { level: "Medium", min: 5, max: 9 },
  { level: "High", min: 10, max: 16 },
  { level: "Critical", min: 20, max: 25 },
];

function matrix(): Matrix {
  return {
    severity: [1, 2, 3, 4, 5].map((level) => ({ level, label: `S${level}`, people: "p", environment: "e", asset: "a" })),
    likelihood: [1, 2, 3, 4, 5].map((level) => ({ level, label: `L${level}`, description: "d" })),
    bands: BANDS,
    cells: [{ severity: 5, likelihood: 3, score: 15, level: "High" }],
    version: 2,
    updated_at: "2026-12-06T10:00:00Z",
  };
}

describe("canEditRisk", () => {
  it("lets only admins edit rules and the matrix", () => {
    expect(canEditRisk("admin")).toBe(true);
    expect(canEditRisk("reviewer")).toBe(false);
    expect(canEditRisk("engineer")).toBe(false);
    expect(canEditRisk(undefined)).toBe(false);
  });
});

describe("describeWhen", () => {
  it("names the anchor, the partner activities and the shared zone and time", () => {
    expect(describeWhen(rule().when, NAMES)).toEqual([
      "The job includes Hot work",
      "and another activity in the job is one of: Fuel transfer, Line breaking",
      "in the same zone, at the same time",
    ]);
  });

  it("describes a missing safeguard check on a single activity", () => {
    const when = { ...rule().when, activities_all: ["confined_space_entry"], activities_any: [], conditions: { same_zone: false, time_overlap: false }, controls_missing_any: ["gas_test_done"] };
    expect(describeWhen(when, NAMES)).toEqual([
      "The job includes Confined-space entry",
      "and this safeguard check isn't confirmed: Gas test done",
    ]);
  });

  it("joins several anchors and several checks, and covers 'any other activity'", () => {
    const when = {
      activities_all: ["hot_work", "line_breaking"],
      activities_any: [],
      any_other_activity: true,
      controls_missing_any: ["gas_test_done", "fire_watch_assigned"],
      conditions: { same_zone: true, time_overlap: false },
    };
    expect(describeWhen(when, NAMES)).toEqual([
      "The job includes Hot work and Line breaking",
      "and any other activity runs in the job",
      "in the same zone",
      "and any of these safeguard checks isn't confirmed: Gas test done, Fire watch assigned",
    ]);
  });

  it("shows the code when the taxonomy doesn't know it", () => {
    const when = { ...rule().when, activities_all: ["scaffolding"] };
    expect(describeWhen(when, NAMES)[0]).toBe("The job includes scaffolding");
  });
});

describe("ruleUpdateFrom", () => {
  it("sends only the version when nothing changed", () => {
    const body = ruleUpdateFrom(rule(), ruleDraftFrom(rule()));
    expect(body).toEqual({ expected_version: 3 });
    expect(hasRuleChanges(body)).toBe(false);
  });

  it("sends the changed fields, the version and a reason", () => {
    const draft = { ...ruleDraftFrom(rule()), base_likelihood: 4, name: "  Hot work near fuel transfer  ", reason: "Two near misses in 2026" };
    const body = ruleUpdateFrom(rule(), draft);
    expect(body).toEqual({ expected_version: 3, base_likelihood: 4, reason: "Two near misses in 2026" });
    expect(hasRuleChanges(body)).toBe(true);
  });

  it("ignores the order activities were ticked in", () => {
    const draft = { ...ruleDraftFrom(rule()), activities_any: ["line_breaking", "fuel_transfer"] };
    expect(ruleUpdateFrom(rule(), draft)).toEqual({ expected_version: 3 });
  });

  it("sends the whole condition block when a part of it changes", () => {
    const draft = { ...ruleDraftFrom(rule()), time_overlap: false };
    expect(ruleUpdateFrom(rule(), draft).when).toEqual({
      ...rule().when,
      conditions: { same_zone: true, time_overlap: false },
    });
  });

  it("drops partner activities and zone/time conditions when the rule has no partner", () => {
    const draft = { ...ruleDraftFrom(rule()), partner: "none" as const, controls_missing_any: ["fire_watch_assigned"] };
    expect(ruleUpdateFrom(rule(), draft).when).toEqual({
      activities_all: ["hot_work"],
      activities_any: [],
      any_other_activity: false,
      controls_missing_any: ["fire_watch_assigned"],
      conditions: { same_zone: false, time_overlap: false },
    });
  });

  it("reads suggested controls one per line and switches a rule off", () => {
    const draft = { ...ruleDraftFrom(rule()), suggested_controls: "Gas monitoring\n\n  Reschedule  \n", is_active: false };
    expect(ruleUpdateFrom(rule(), draft)).toEqual({
      expected_version: 3,
      suggested_controls: ["Gas monitoring", "Reschedule"],
      is_active: false,
    });
  });
});

describe("ruleCreateFrom", () => {
  it("builds a full rule from the form, with 'any other activity' as the partner", () => {
    const draft = {
      ...emptyRuleDraft(),
      code: " r-lift-02 ",
      name: "Lifting over people",
      hazard: "flammable_atmosphere",
      activities_all: ["hot_work"],
      partner: "any_other" as const,
      activities_any: ["fuel_transfer"], // left over from an earlier choice: not sent
      same_zone: true,
      base_severity: 4,
      base_likelihood: 2,
      rationale: "Loads can fall.",
      suggested_controls: "Exclusion zone",
    };
    expect(ruleCreateFrom(draft)).toEqual({
      code: "R-LIFT-02",
      name: "Lifting over people",
      hazard: "flammable_atmosphere",
      when: {
        activities_all: ["hot_work"],
        activities_any: [],
        any_other_activity: true,
        controls_missing_any: [],
        conditions: { same_zone: true, time_overlap: true }, // a new rule starts with both ticked
      },
      base_severity: 4,
      base_likelihood: 2,
      rationale: "Loads can fall.",
      suggested_controls: ["Exclusion zone"],
      is_active: true,
    });
  });
});

describe("splitProblems", () => {
  it("splits the server's list of problems", () => {
    expect(splitProblems("R-X: unknown activity 'a'; R-X: needs a second activity or a missing safeguard")).toEqual([
      "R-X: unknown activity 'a'",
      "R-X: needs a second activity or a missing safeguard",
    ]);
  });
});

describe("levelOf", () => {
  it("reads a cell's level from the server's matrix", () => {
    expect(levelOf(matrix(), 5, 3)).toEqual({ score: 15, level: "High" });
    expect(levelOf(matrix(), 1, 1)).toEqual({ score: 1, level: null }); // not in the cells sent
    expect(levelOf(undefined, 2, 2)).toEqual({ score: 4, level: null });
  });
});

describe("previewCells", () => {
  it("bands every cell of the 5x5 grid", () => {
    const cells = previewCells(BANDS);
    expect(cells).toHaveLength(25);
    expect(cells.find((c) => c.severity === 5 && c.likelihood === 3)).toEqual({ severity: 5, likelihood: 3, score: 15, levels: ["High"] });
  });

  it("shows a score in no band and a score in two bands", () => {
    const bands = [
      { level: "Low" as const, min: 1, max: 4 },
      { level: "Medium" as const, min: 6, max: 10 },
      { level: "High" as const, min: 10, max: 16 },
      { level: "Critical" as const, min: 20, max: 25 },
    ];
    const cells = previewCells(bands);
    expect(cells.find((c) => c.score === 5)?.levels).toEqual([]);
    expect(cells.find((c) => c.score === 10)?.levels).toEqual(["Medium", "High"]);
  });
});

describe("matrixUpdateFrom", () => {
  it("sends the whole matrix with the version and a trimmed reason", () => {
    const draft = { ...matrixDraftFrom(matrix()), reason: "  Company standard rev 4 " };
    draft.bands = draft.bands.map((band) => (band.level === "High" ? { ...band, max: 19 } : band));
    const body = matrixUpdateFrom(matrix(), draft);
    expect(body.expected_version).toBe(2);
    expect(body.reason).toBe("Company standard rev 4");
    expect(body.bands[2]).toEqual({ level: "High", min: 10, max: 19 });
    expect(body.severity).toHaveLength(5);
    expect(body.likelihood).toHaveLength(5);
  });

  it("leaves the reason out when it's blank", () => {
    expect(matrixUpdateFrom(matrix(), matrixDraftFrom(matrix()))).not.toHaveProperty("reason");
  });
});

describe("missingFields", () => {
  it("names each empty required field in plain words", () => {
    expect(missingFields({ ...emptyRuleDraft(), suggested_controls: " \n " }, { creating: true })).toEqual([
      "Enter a code, like R-HW-FUEL-02.",
      "Enter a name.",
      "Choose the hazard.",
      "Tick at least one activity the job includes.",
      "Tick at least one partner activity, or choose another kind of second activity.",
      "Explain why the rule matters.",
      "Add at least one suggested control.",
    ]);
  });

  it("asks for a missing safeguard check when there's no second activity", () => {
    const draft = { ...ruleDraftFrom(rule()), partner: "none" as const };
    expect(missingFields(draft, { creating: false })).toEqual([
      "Tick at least one safeguard check: without a second activity, the rule fires on a missing check.",
    ]);
  });

  it("finds nothing missing in a complete rule", () => {
    expect(missingFields(ruleDraftFrom(rule()), { creating: false })).toEqual([]);
  });
});
