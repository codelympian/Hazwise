import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Matrix, Rule, Taxonomy } from "@/lib/risk";
import { previewCells } from "@/lib/risk";
import { renderWithQuery } from "@/test/render";

import { MatrixForm } from "./matrix-form";
import { MatrixGrid } from "./matrix-grid";
import { RiskLevelBadge } from "./risk-level-badge";
import { RuleForm } from "./rule-form";
import { RuleView } from "./rule-detail";
import { RulesTable } from "./rules-table";
import { TaxonomyView } from "./taxonomy-view";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const TAXONOMY: Taxonomy = {
  activities: [
    {
      code: "hot_work",
      name: "Hot work",
      description: "Welding, cutting and grinding.",
      synonyms: ["welding"],
      hazards: [{ code: "flammable_atmosphere", name: "Flammable atmosphere", rationale: "Sparks ignite vapour." }],
    },
    { code: "fuel_transfer", name: "Fuel transfer", description: "Moving fuel.", synonyms: [], hazards: [] },
    { code: "line_breaking", name: "Line breaking", description: "Opening a line.", synonyms: [], hazards: [] },
  ],
  hazards: [
    { code: "flammable_atmosphere", name: "Flammable atmosphere", description: "Vapour in range.", synonyms: [] },
    { code: "toxic_gas", name: "Toxic gas", description: "H2S and similar.", synonyms: ["h2s"] },
  ],
  controls: [{ code: "gas_test_done", name: "Gas test done", description: "A test before work." }],
};

const MATRIX: Matrix = {
  severity: [1, 2, 3, 4, 5].map((level) => ({ level, label: ["Negligible", "Minor", "Moderate", "Major", "Catastrophic"][level - 1], people: `people ${level}`, environment: `env ${level}`, asset: `asset ${level}` })),
  likelihood: [1, 2, 3, 4, 5].map((level) => ({ level, label: ["Rare", "Unlikely", "Possible", "Likely", "Almost certain"][level - 1], description: `desc ${level}` })),
  bands: [
    { level: "Low", min: 1, max: 4 },
    { level: "Medium", min: 5, max: 9 },
    { level: "High", min: 10, max: 16 },
    { level: "Critical", min: 20, max: 25 },
  ],
  cells: previewCells([
    { level: "Low", min: 1, max: 4 },
    { level: "Medium", min: 5, max: 9 },
    { level: "High", min: 10, max: 16 },
    { level: "Critical", min: 20, max: 25 },
  ]).map((c) => ({ severity: c.severity, likelihood: c.likelihood, score: c.score, level: c.levels[0] })),
  version: 1,
  updated_at: "2026-12-06T10:00:00Z",
};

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

describe("RiskLevelBadge", () => {
  it("says the level in words, not by colour alone", () => {
    render(<RiskLevelBadge level="Critical" />);
    expect(screen.getByText("Critical")).toBeInTheDocument();
  });
});

describe("MatrixGrid", () => {
  it("is a table with severity rows and likelihood columns", () => {
    render(<MatrixGrid caption="Risk matrix" severity={MATRIX.severity} likelihood={MATRIX.likelihood} cells={previewCells(MATRIX.bands)} />);
    const table = screen.getByRole("table", { name: "Risk matrix" });
    expect(within(table).getByRole("rowheader", { name: /5 Catastrophic/ })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: /3 Possible/ })).toBeInTheDocument();
    const row = within(table).getByRole("rowheader", { name: /5 Catastrophic/ }).closest("tr") as HTMLElement;
    expect(within(row).getAllByRole("cell")[2]).toHaveTextContent("15High");
  });

  it("shows a score in no band and a score in two bands", () => {
    const bands = [...MATRIX.bands.slice(0, 1), { level: "Medium" as const, min: 6, max: 10 }, ...MATRIX.bands.slice(2)];
    render(<MatrixGrid caption="Preview" severity={MATRIX.severity} likelihood={MATRIX.likelihood} cells={previewCells(bands)} />);
    expect(screen.getAllByText("No band").length).toBeGreaterThan(0); // score 5
    expect(screen.getAllByText("Medium and High").length).toBeGreaterThan(0); // score 10
  });
});

describe("RulesTable", () => {
  it("links each rule and shows its level and whether it's on", () => {
    render(<RulesTable rules={[rule(), rule({ id: "r2", code: "R-OFF-01", name: "Old rule", is_active: false, base_level: "Low", base_score: 2, base_severity: 1, base_likelihood: 2 })]} />);
    expect(screen.getByRole("link", { name: "Hot work near fuel transfer" })).toHaveAttribute("href", "/risk-rules/r1");
    const off = screen.getByRole("link", { name: "Old rule" }).closest("tr") as HTMLElement;
    expect(within(off).getByText("Switched off")).toBeInTheDocument();
    expect(within(off).getByText("Low")).toBeInTheDocument();
  });

  it("says when no rule matches", () => {
    render(<RulesTable rules={[]} />);
    expect(screen.getByText("No rules match.")).toBeInTheDocument();
  });
});

describe("RuleView", () => {
  it("describes when the rule fires, and offers no edit to an engineer", () => {
    renderWithQuery(<RuleView rule={rule()} taxonomy={TAXONOMY} matrix={MATRIX} editable={false} />);
    expect(screen.getByText("The job includes Hot work")).toBeInTheDocument();
    expect(screen.getByText("and another activity in the job is one of: Fuel transfer, Line breaking")).toBeInTheDocument();
    expect(screen.getByText(/5 Catastrophic × 3 Possible = 15/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit rule/ })).not.toBeInTheDocument();
  });

  it("lets an admin open the editor", async () => {
    renderWithQuery(<RuleView rule={rule()} taxonomy={TAXONOMY} matrix={MATRIX} editable />);
    await userEvent.click(screen.getByRole("button", { name: /Edit rule/ }));
    expect(screen.getByRole("form", { name: "Edit rule" })).toBeInTheDocument();
  });
});

describe("RuleForm", () => {
  const props = { taxonomy: TAXONOMY, matrix: MATRIX, onCancel: () => {}, saving: false, problems: [] };

  it("sends only what the admin changed, with the version", async () => {
    const onSubmit = vi.fn();
    render(<RuleForm {...props} rule={rule()} onSubmit={onSubmit} />);
    const partners = screen.getByRole("group", { name: /Another activity in the job/ });
    await userEvent.click(within(partners).getByRole("checkbox", { name: "Line breaking" }));
    await userEvent.selectOptions(screen.getByLabelText("Likelihood"), "4");
    await userEvent.type(screen.getByLabelText(/Reason/), "Two near misses");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(onSubmit).toHaveBeenCalledWith({
      expected_version: 3,
      when: { ...rule().when, activities_any: ["fuel_transfer"] },
      base_likelihood: 4,
      reason: "Two near misses",
    });
  });

  it("shows the level the new score lands in", async () => {
    render(<RuleForm {...props} rule={rule()} onSubmit={() => {}} />);
    expect(screen.getByText(/Score 15/)).toHaveTextContent("High");
    await userEvent.selectOptions(screen.getByLabelText("Likelihood"), "4");
    expect(screen.getByText(/Score 20/)).toHaveTextContent("Critical");
  });

  it("says so when nothing changed, instead of saving", async () => {
    const onSubmit = vi.fn();
    render(<RuleForm {...props} rule={rule()} onSubmit={onSubmit} />);
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Nothing has changed");
  });

  it("turns off zone and time when the rule has no partner activity", async () => {
    render(<RuleForm {...props} rule={rule()} onSubmit={() => {}} />);
    await userEvent.click(screen.getByRole("radio", { name: /No second activity/ }));
    expect(screen.getByRole("checkbox", { name: /Same zone/ })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /Same time/ })).toBeDisabled();
  });

  it("names an empty required field in plain words, without sending", async () => {
    const onSubmit = vi.fn();
    render(<RuleForm {...props} rule={rule()} onSubmit={onSubmit} />);
    await userEvent.click(within(screen.getByRole("group", { name: /The job includes/ })).getByRole("checkbox", { name: "Hot work" }));
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Tick at least one activity the job includes.");
  });

  it("lists every problem the server found", () => {
    render(<RuleForm {...props} rule={rule()} onSubmit={() => {}} problems={["R-X: unknown activity 'a'", "R-X: needs a second activity or a missing safeguard"]} />);
    const alert = screen.getByRole("alert");
    expect(within(alert).getAllByRole("listitem")).toHaveLength(2);
  });

  it("creates a rule with a code", async () => {
    const onSubmit = vi.fn();
    render(<RuleForm {...props} onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Code"), "R-NEW-01");
    await userEvent.type(screen.getByLabelText("Name"), "New rule");
    await userEvent.selectOptions(screen.getByLabelText("Hazard"), "toxic_gas");
    await userEvent.click(within(screen.getByRole("group", { name: /The job includes/ })).getByRole("checkbox", { name: "Hot work" }));
    await userEvent.click(within(screen.getByRole("group", { name: /Another activity in the job/ })).getByRole("checkbox", { name: "Fuel transfer" }));
    await userEvent.type(screen.getByLabelText("Why it matters"), "Because.");
    await userEvent.type(screen.getByLabelText(/Suggested controls/), "Separate them");
    await userEvent.click(screen.getByRole("button", { name: "Create rule" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        code: "R-NEW-01",
        hazard: "toxic_gas",
        when: expect.objectContaining({ activities_all: ["hot_work"], activities_any: ["fuel_transfer"] }),
        suggested_controls: ["Separate them"],
      }),
    );
  });
});

describe("TaxonomyView", () => {
  it("filters activities, hazards and checks by name, code or synonym", async () => {
    render(<TaxonomyView taxonomy={TAXONOMY} />);
    expect(screen.getByRole("heading", { name: /Activities \(3\)/ })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Filter the taxonomy"), "h2s");
    expect(screen.getByRole("heading", { name: /Hazards \(1 of 2\)/ })).toBeInTheDocument();
    expect(screen.getByText("Toxic gas")).toBeInTheDocument();
    expect(screen.queryByText("Fuel transfer")).not.toBeInTheDocument();
  });

  it("shows what each activity can cause, and why", () => {
    render(<TaxonomyView taxonomy={TAXONOMY} />);
    expect(screen.getByText("Sparks ignite vapour.")).toBeInTheDocument();
  });
});

describe("MatrixForm", () => {
  it("previews a gap before saving, and sends the whole matrix", async () => {
    const onSubmit = vi.fn();
    render(<MatrixForm matrix={MATRIX} onSubmit={onSubmit} onCancel={() => {}} saving={false} problems={[]} />);
    const minMedium = screen.getByLabelText("Medium: lowest score");
    await userEvent.clear(minMedium);
    await userEvent.type(minMedium, "6");
    expect(screen.getAllByText("No band").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Save matrix" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ expected_version: 1, bands: expect.arrayContaining([{ level: "Medium", min: 6, max: 9 }]) }),
    );
  });
});
