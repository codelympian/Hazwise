import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Assessment, Finding, JobActivity } from "@/lib/assessments";
import type { Matrix, Taxonomy } from "@/lib/risk";
import { previewCells } from "@/lib/risk";
import { renderWithQuery } from "@/test/render";

// Only the network edge is mocked: the components, hooks and React Query run for real.
const api = vi.hoisted(() => ({ GET: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), POST: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  api,
}));

const nav = vi.hoisted(() => ({ search: "", pushed: [] as string[] }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/jobs/a1",
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ push: (url: string) => nav.pushed.push(url), replace: vi.fn() }),
}));
vi.mock("next/link", () => ({
  // `scroll` is a Link prop, not an <a> attribute: keep it off the DOM element.
  default: ({ href, children, scroll, ...rest }: { href: string; children: React.ReactNode; scroll?: boolean }) => (
    <a href={href} data-scroll={String(scroll ?? true)} {...rest}>
      {children}
    </a>
  ),
}));

const { AssessmentsTable } = await import("./assessments-list");
const { AssessmentView } = await import("./assessment-detail");
const { ActivitiesStep } = await import("./setup-steps");
const { RunStep } = await import("./run-step");
const { FindingCard, FindingsMatrix } = await import("./findings");
const { ReviewStep, editBody } = await import("./review-step");
const { NewAssessment } = await import("./new-assessment");

const ok = <T,>(data: T, status = 200) => ({ data, response: new Response(null, { status }) });

const TAXONOMY: Taxonomy = {
  activities: [
    { code: "hot_work", name: "Hot work", description: "", synonyms: ["welding"], hazards: [] },
    { code: "fuel_transfer", name: "Fuel transfer", description: "", synonyms: [], hazards: [] },
  ],
  hazards: [{ code: "flammable_atmosphere", name: "Flammable atmosphere", description: "", synonyms: [] }],
  controls: [{ code: "gas_test_done", name: "Gas test done", description: "A test before work." }],
};

const BANDS = [
  { level: "Low" as const, min: 1, max: 4 },
  { level: "Medium" as const, min: 5, max: 9 },
  { level: "High" as const, min: 10, max: 16 },
  { level: "Critical" as const, min: 20, max: 25 },
];
const MATRIX: Matrix = {
  severity: [1, 2, 3, 4, 5].map((level) => ({ level, label: `S${level}`, people: "", environment: "", asset: "" })),
  likelihood: [1, 2, 3, 4, 5].map((level) => ({ level, label: `L${level}`, description: "" })),
  bands: BANDS,
  cells: previewCells(BANDS).map((c) => ({ severity: c.severity, likelihood: c.likelihood, score: c.score, level: c.levels[0] })),
  version: 1,
  updated_at: "2026-12-06T10:00:00Z",
};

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
    rule_version: 1,
    title: "Hot work near fuel transfer",
    description: "Sparks can ignite vapour [E1].",
    citations: ["E1"],
    why_flagged: { rule: "R-HW-FUEL-01", pairs: [], missing_controls: ["gas_test_done"] },
    hazard: { code: "flammable_atmosphere", name: "Flammable atmosphere" },
    activity_ids: ["l1"],
    potential_consequences: "Fire",
    inherent: { severity: 5, likelihood: 3, score: 15, level: "High" },
    residual: null,
    residual_reason: null,
    suggested_controls: ["Gas test before work"],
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

const PERMS = { can_edit: true, can_run: true, can_submit: false, can_review: false, can_sign_off: false };

function assessment(overrides: Partial<Assessment> = {}): Assessment {
  return {
    id: "a1",
    title: "Valve change on fuel line 3",
    description: "",
    site: "Tank farm",
    planned_start: null,
    planned_end: null,
    timezone: "UTC",
    existing_controls: "",
    controls_in_place: [],
    permits: [],
    status: "draft",
    run_status: "idle",
    run_error: null,
    run_started_at: null,
    analysed_at: null,
    explanation_error: null,
    llm_model: null,
    prompt_version: null,
    created_by: { id: "u1", full_name: "Erin Engineer" },
    created_at: "2026-12-07T08:00:00Z",
    updated_at: "2026-12-07T08:00:00Z",
    reviewer: null,
    reviewed_at: null,
    sign_off_note: null,
    version: 3,
    usage: { input_tokens: 0, output_tokens: 0, cost_usd: "0" },
    activities: [line()],
    findings: [],
    pending_count: 0,
    permissions: PERMS,
    mapping_error: null,
    history: [],
    ...overrides,
  };
}

const noop = () => {};

beforeEach(() => {
  vi.clearAllMocks();
  nav.search = "";
  nav.pushed = [];
  api.GET.mockReturnValue(new Promise(() => {})); // background refetches never land
});

describe("assessment history", () => {
  it("says how to start when there are no assessments", () => {
    renderWithQuery(<AssessmentsTable items={[]} filtered={false} />);
    expect(screen.getByText(/No assessments yet/)).toBeInTheDocument();
  });

  it("shows the highest risk and what still awaits review", () => {
    renderWithQuery(
      <AssessmentsTable
        filtered={false}
        items={[
          {
            id: "a1",
            title: "Valve change",
            site: null,
            status: "in_review",
            run_status: "done",
            created_by: { id: "u1", full_name: "Erin Engineer" },
            created_at: "2026-12-07T08:00:00Z",
            analysed_at: "2026-12-07T08:05:00Z",
            reviewer: null,
            reviewed_at: null,
            finding_count: 3,
            pending_count: 2,
            highest_level: "Critical",
          },
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: "Valve change" })).toHaveAttribute("href", "/jobs/a1");
    expect(screen.getByText("Critical")).toBeInTheDocument();
    expect(screen.getByText("2 awaiting review")).toBeInTheDocument();
  });
});

describe("new assessment", () => {
  it("sends the browser's timezone, so findings explain times as they were planned", async () => {
    api.POST.mockResolvedValue(ok(assessment(), 201));
    renderWithQuery(<NewAssessment />);
    await userEvent.type(screen.getByLabelText(/Job title/), "Weld repair");
    await userEvent.click(screen.getByRole("button", { name: "Create and add activities" }));
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    expect(api.POST).toHaveBeenCalledWith(
      "/assessments",
      expect.objectContaining({ body: expect.objectContaining({ title: "Weld repair", timezone: zone }) }),
    );
  });
});

describe("stepper", () => {
  it("marks the current step, shows the disclaimer and names the step", () => {
    nav.search = "step=findings";
    renderWithQuery(<AssessmentView assessment={assessment()} taxonomy={TAXONOMY} matrix={MATRIX} />);
    expect(screen.getByRole("link", { current: "step" })).toHaveTextContent("Findings");
    expect(screen.getByText("Decision support only")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: /Step 5 of 7: Findings/ })).toBeInTheDocument();
  });
});

describe("activities", () => {
  it("asks to confirm an unconfirmed match", () => {
    const a = assessment({ activities: [line({ mapping_confirmed: false })] });
    renderWithQuery(<ActivitiesStep assessment={a} taxonomy={TAXONOMY} onDone={noop} />);
    expect(screen.getByText(/Not confirmed yet/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "This match is right" })).not.toBeChecked();
  });

  it("sends an edited line without its old match, so the server matches the new words", async () => {
    const user = userEvent.setup();
    api.PUT.mockResolvedValue(ok(assessment({ version: 4 })));
    renderWithQuery(<ActivitiesStep assessment={assessment()} taxonomy={TAXONOMY} onDone={noop} />);

    const text = screen.getByLabelText("What is being done");
    await user.clear(text);
    await user.type(text, "Fuel transfer to the bowser");
    expect(screen.getByText("Matched to the catalogue when you save.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save and continue" }));

    expect(api.PUT).toHaveBeenCalledTimes(1);
    const body = api.PUT.mock.calls[0][1].body;
    expect(body.expected_version).toBe(3);
    expect(body.activities).toEqual([
      expect.objectContaining({ raw_text: "Fuel transfer to the bowser", activity_code: null, confirmed: false, zone: "Tank farm" }),
    ]);
  });

  it("is read-only for someone who can't edit", () => {
    const a = assessment({ permissions: { ...PERMS, can_edit: false } });
    renderWithQuery(<ActivitiesStep assessment={a} taxonomy={TAXONOMY} onDone={noop} />);
    expect(screen.queryByRole("button", { name: /Save/ })).not.toBeInTheDocument();
    expect(screen.getByText("Only the author or an admin can change this draft.")).toBeInTheDocument();
  });
});

describe("run", () => {
  it("lists what blocks a run and keeps Run disabled", () => {
    const a = assessment({ activities: [line({ mapping_confirmed: false })], permissions: { ...PERMS, can_run: false } });
    renderWithQuery(<RunStep assessment={a} onSeeFindings={noop} goTo={noop} />);
    expect(screen.getByText("Confirm the activity for line 1.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run analysis" })).toBeDisabled();
  });

  it("starts the run with the version on screen and shows progress", async () => {
    const user = userEvent.setup();
    api.POST.mockResolvedValue(ok(assessment({ run_status: "queued", version: 4 }), 202));
    renderWithQuery(<RunStep assessment={assessment()} onSeeFindings={noop} goTo={noop} />);
    await user.click(screen.getByRole("button", { name: "Run analysis" }));
    expect(api.POST).toHaveBeenCalledWith("/assessments/{assessment_id}/run", expect.objectContaining({ body: { expected_version: 3 } }));
  });

  it("says the analysis is running", () => {
    const a = assessment({ run_status: "running", permissions: { ...PERMS, can_edit: false, can_run: false } });
    renderWithQuery(<RunStep assessment={a} onSeeFindings={noop} goTo={noop} />);
    expect(screen.getByRole("status")).toHaveTextContent("Analysing…");
  });

  it("shows the model, tokens and cost of a run only when the API sends them (admins, ADR-075)", () => {
    const done = { run_status: "done", status: "in_review", llm_model: "claude-sonnet-5-5", prompt_version: "risk-v3" } as const;
    const usage = { input_tokens: 1000, output_tokens: 200, cost_usd: "0.006" };
    const { unmount } = renderWithQuery(
      <RunStep assessment={assessment({ ...done, usage })} onSeeFindings={noop} goTo={noop} />,
    );
    expect(screen.getByText(/Model claude-sonnet-5-5, prompt risk-v3\. 1200 tokens, \$0\.006\./)).toBeInTheDocument();
    unmount();

    renderWithQuery(<RunStep assessment={assessment({ ...done, usage: null })} onSeeFindings={noop} goTo={noop} />);
    expect(screen.getByRole("button", { name: "See the findings" })).toBeInTheDocument();
    expect(screen.queryByText(/tokens/)).toBeNull();
    expect(screen.queryByText(/claude-sonnet-5-5/)).toBeNull();
  });
});

describe("findings", () => {
  it("labels an AI suggestion and keeps proposed controls apart", () => {
    const f = finding({ source: "ai_suggested", inherent: null, confidence: "low", why_flagged: {} });
    renderWithQuery(<FindingCard finding={f} assessment={assessment()} taxonomy={TAXONOMY} />);
    expect(screen.getByText("AI-suggested")).toBeInTheDocument();
    expect(screen.getByText("Proposed additional controls")).toBeInTheDocument();
    expect(screen.getByText(/Suggested by the AI model, not by a rule/)).toBeInTheDocument();
  });

  it("says which safeguard check was missing", () => {
    renderWithQuery(<FindingCard finding={finding()} assessment={assessment()} taxonomy={TAXONOMY} />);
    expect(screen.getByText("Safeguard check not confirmed: Gas test done.")).toBeInTheDocument();
  });

  it("lists the job's checks, other controls and permits as existing controls", () => {
    const a = assessment({
      controls_in_place: ["gas_test_done"],
      existing_controls: "Barriers around the bowser",
      permits: [{ type: "Hot work permit", reference: "HW-1042" }],
    });
    renderWithQuery(<FindingCard finding={finding()} assessment={a} taxonomy={TAXONOMY} />);
    expect(
      screen.getByText("Gas test done; Barriers around the bowser; Hot work permit (HW-1042)"),
    ).toBeInTheDocument();
  });

  it("counts findings per matrix cell and lists a chosen cell", async () => {
    const user = userEvent.setup();
    const findings = [
      finding(),
      finding({ id: "f2", title: "Second" }),
      finding({ id: "f3", source: "taxonomy", inherent: null, title: "Unscored" }),
    ];
    renderWithQuery(<FindingsMatrix findings={findings} matrix={MATRIX} />);
    const row = screen.getByRole("rowheader", { name: /S5/ }).closest("tr")!;
    const cell = within(row).getByRole("button", { name: /2 findings/ });
    await user.click(cell);
    expect(cell).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: "Severity 5, likelihood 3: 2 findings" })).toBeInTheDocument();
    expect(screen.getByText(/1 unscored finding/)).toBeInTheDocument();
  });
});

describe("review", () => {
  const inReview = (perms: Partial<Assessment["permissions"]>, more: Partial<Assessment> = {}) =>
    assessment({
      status: "in_review",
      run_status: "done",
      findings: [finding()],
      pending_count: 1,
      permissions: { ...PERMS, can_edit: false, can_run: false, ...perms },
      ...more,
    });

  it("doesn't offer review controls to the author (four eyes)", () => {
    renderWithQuery(<ReviewStep assessment={inReview({})} taxonomy={TAXONOMY} matrix={MATRIX} goTo={noop} />);
    expect(screen.getByText(/Submitted and waiting for review/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Accept/ })).not.toBeInTheDocument();
  });

  it("needs a reason before rejecting", async () => {
    const user = userEvent.setup();
    api.PATCH.mockResolvedValue(ok(inReview({ can_review: true }, { version: 4 })));
    renderWithQuery(
      <ReviewStep assessment={inReview({ can_review: true })} taxonomy={TAXONOMY} matrix={MATRIX} goTo={noop} />,
    );
    await user.click(screen.getByRole("button", { name: /Reject/ }));
    await user.click(screen.getByRole("button", { name: "Reject finding" }));
    expect(screen.getByText("Say why the finding is rejected.")).toBeInTheDocument();
    expect(api.PATCH).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/Why reject it/), "Not relevant: the line is isolated");
    await user.click(screen.getByRole("button", { name: "Reject finding" }));
    expect(api.PATCH.mock.calls[0][1].body).toEqual({
      decision: "reject",
      note: "Not relevant: the line is isolated",
      expected_version: 3,
    });
  });

  it("shows a decided finding's decision, with a way to change it", async () => {
    const user = userEvent.setup();
    const a = inReview({ can_review: true }, { findings: [finding({ review_status: "accepted" })], pending_count: 0 });
    renderWithQuery(<ReviewStep assessment={a} taxonomy={TAXONOMY} matrix={MATRIX} goTo={noop} />);
    expect(screen.getByText("Accepted")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Accept/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Change decision" }));
    expect(screen.getByRole("button", { name: /Reject/ })).toBeInTheDocument();
  });

  it("shows the audit trail with who did what", () => {
    const a = inReview(
      {},
      {
        history: [
          {
            action: "assessment.submitted",
            actor: { id: "u1", full_name: "Erin Engineer" },
            finding_id: null,
            changes: { status: "in_review" },
            created_at: "2026-12-08T09:00:00Z",
          },
        ],
      },
    );
    renderWithQuery(<ReviewStep assessment={a} taxonomy={TAXONOMY} matrix={MATRIX} goTo={noop} />);
    const trail = screen.getByRole("region", { name: "Audit trail" });
    expect(within(trail).getByText("Erin Engineer")).toBeInTheDocument();
    expect(within(trail).getByText(/Submitted for review/)).toBeInTheDocument();
  });

  it("keeps sign-off disabled until every finding has a decision", () => {
    renderWithQuery(
      <ReviewStep assessment={inReview({ can_review: true })} taxonomy={TAXONOMY} matrix={MATRIX} goTo={noop} />,
    );
    expect(screen.getByRole("button", { name: "Sign off assessment" })).toBeDisabled();
    expect(screen.getByText("Decide every finding first.")).toBeInTheDocument();
  });
});

describe("an edit by the reviewer", () => {
  const draft = {
    title: "Hot work near fuel transfer",
    description: "Sparks can ignite vapour [E1].",
    controls: "Gas test before work",
    severity: "unset",
    likelihood: "unset",
    reason: "",
    note: "",
  };

  it("sends only what changed", () => {
    expect(editBody(finding(), { ...draft, title: "Hot work beside fuel transfer" })).toEqual({
      body: { title: "Hot work beside fuel transfer" },
      problem: null,
    });
  });

  it("refuses a residual risk above the inherent risk, or without a reason", () => {
    expect(editBody(finding(), { ...draft, severity: "5", likelihood: "4", reason: "x" }).problem).toBe(
      "Residual risk can't be higher than the inherent risk.",
    );
    expect(editBody(finding(), { ...draft, severity: "4", likelihood: "2" }).problem).toBe(
      "Give a reason for the residual risk.",
    );
    expect(editBody(finding(), { ...draft, severity: "4" }).problem).toBe("Set both residual severity and likelihood.");
  });

  it("sends a lower residual risk with its reason", () => {
    expect(editBody(finding(), { ...draft, severity: "4", likelihood: "2", reason: "Fuel line isolated" }).body).toEqual({
      residual_severity: 4,
      residual_likelihood: 2,
      residual_reason: "Fuel line isolated",
    });
  });

  it("says when nothing changed", () => {
    expect(editBody(finding(), draft).problem).toMatch(/Nothing changed/);
  });
});
