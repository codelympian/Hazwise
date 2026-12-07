"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";
import type { Role } from "@/lib/incidents";

export type Taxonomy = components["schemas"]["TaxonomyOut"];
export type Rule = components["schemas"]["RuleOut"];
export type RuleWhen = components["schemas"]["RuleWhen"];
export type RuleCreate = components["schemas"]["RuleCreate"];
export type RuleUpdate = components["schemas"]["RuleUpdate"];
export type Matrix = components["schemas"]["MatrixOut"];
export type MatrixUpdate = components["schemas"]["MatrixUpdate"];
export type Band = components["schemas"]["Band"];
export type SeverityLevel = components["schemas"]["SeverityLevel"];
export type LikelihoodLevel = components["schemas"]["LikelihoodLevel"];
export type RiskLevel = Band["level"];

export const RISK_LEVELS: readonly RiskLevel[] = ["Low", "Medium", "High", "Critical"];
export const SCALE = [1, 2, 3, 4, 5] as const;

/** Rules and the matrix are edited by admins only; everyone in the org reads them (ADR-050). */
export function canEditRisk(role: Role | undefined): boolean {
  return role === "admin";
}

// ------------------------------------------------------------------ describing

export type Names = {
  activities: Map<string, string>;
  hazards: Map<string, string>;
  controls: Map<string, string>;
};

export function namesFrom(taxonomy: Taxonomy | undefined): Names {
  const map = (items: { code: string; name: string }[] | undefined) =>
    new Map((items ?? []).map((item) => [item.code, item.name]));
  return {
    activities: map(taxonomy?.activities),
    hazards: map(taxonomy?.hazards),
    controls: map(taxonomy?.controls),
  };
}

const nameOf = (names: Map<string, string>, code: string) => names.get(code) ?? code;

/** A rule's conditions as short lines that read as one sentence. */
export function describeWhen(when: RuleWhen, names: Names): string[] {
  const activities = (codes: string[]) => codes.map((code) => nameOf(names.activities, code));
  const lines = [`The job includes ${activities(when.activities_all).join(" and ")}`];
  if (when.activities_any.length > 0) {
    lines.push(`and another activity in the job is one of: ${activities(when.activities_any).join(", ")}`);
  }
  if (when.any_other_activity) lines.push("and any other activity runs in the job");
  const { same_zone, time_overlap } = when.conditions;
  if (same_zone || time_overlap) {
    lines.push([same_zone && "in the same zone", time_overlap && "at the same time"].filter(Boolean).join(", "));
  }
  const checks = when.controls_missing_any.map((code) => nameOf(names.controls, code));
  if (checks.length === 1) lines.push(`and this safeguard check isn't confirmed: ${checks[0]}`);
  if (checks.length > 1) lines.push(`and any of these safeguard checks isn't confirmed: ${checks.join(", ")}`);
  return lines;
}

/** The server lists every problem with a rule or matrix in one message, joined by "; ". */
export function splitProblems(message: string): string[] {
  return message
    .split("; ")
    .map((part) => part.trim())
    .filter(Boolean);
}

/** A rule's score and its level, read from the server's banded cells (never re-banded here). */
export function levelOf(
  matrix: Matrix | undefined,
  severity: number,
  likelihood: number,
): { score: number; level: RiskLevel | null } {
  const cell = matrix?.cells.find((c) => c.severity === severity && c.likelihood === likelihood);
  return { score: severity * likelihood, level: cell?.level ?? null };
}

// ------------------------------------------------------------------ rule form

/** "none": the rule fires on a missing safeguard check alone (ADR-048). */
export type Partner = "none" | "any_of" | "any_other";

export type RuleDraft = {
  code: string;
  name: string;
  hazard: string;
  activities_all: string[];
  partner: Partner;
  activities_any: string[];
  controls_missing_any: string[];
  same_zone: boolean;
  time_overlap: boolean;
  base_severity: number;
  base_likelihood: number;
  rationale: string;
  suggested_controls: string; // one per line
  is_active: boolean;
  reason: string;
};

export function emptyRuleDraft(): RuleDraft {
  return {
    code: "",
    name: "",
    hazard: "",
    activities_all: [],
    partner: "any_of",
    activities_any: [],
    controls_missing_any: [],
    same_zone: true,
    time_overlap: true,
    base_severity: 3,
    base_likelihood: 3,
    rationale: "",
    suggested_controls: "",
    is_active: true,
    reason: "",
  };
}

export function ruleDraftFrom(rule: Rule): RuleDraft {
  const { when } = rule;
  return {
    code: rule.code,
    name: rule.name,
    hazard: rule.hazard.code,
    activities_all: [...when.activities_all],
    partner: when.any_other_activity ? "any_other" : when.activities_any.length > 0 ? "any_of" : "none",
    activities_any: [...when.activities_any],
    controls_missing_any: [...when.controls_missing_any],
    same_zone: when.conditions.same_zone,
    time_overlap: when.conditions.time_overlap,
    base_severity: rule.base_severity,
    base_likelihood: rule.base_likelihood,
    rationale: rule.rationale,
    suggested_controls: rule.suggested_controls.join("\n"),
    is_active: rule.is_active,
    reason: "",
  };
}

const lines = (text: string): string[] =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

/**
 * The `when` block the form describes. Without a partner activity, zone and time
 * conditions mean nothing, so they're dropped rather than sent for the server to reject.
 */
export function whenFrom(draft: RuleDraft): RuleWhen {
  const paired = draft.partner !== "none";
  return {
    activities_all: draft.activities_all,
    activities_any: draft.partner === "any_of" ? draft.activities_any : [],
    any_other_activity: draft.partner === "any_other",
    controls_missing_any: draft.controls_missing_any,
    conditions: { same_zone: paired && draft.same_zone, time_overlap: paired && draft.time_overlap },
  };
}

/** Lists compare as sets: ticking boxes in another order isn't a change. */
function sameWhen(a: RuleWhen, b: RuleWhen): boolean {
  const key = (when: RuleWhen) =>
    JSON.stringify({
      ...when,
      activities_all: [...when.activities_all].sort(),
      activities_any: [...when.activities_any].sort(),
      controls_missing_any: [...when.controls_missing_any].sort(),
    });
  return key(a) === key(b);
}

export function ruleCreateFrom(draft: RuleDraft): RuleCreate {
  return {
    code: draft.code.trim().toUpperCase(),
    name: draft.name.trim(),
    hazard: draft.hazard,
    when: whenFrom(draft),
    base_severity: draft.base_severity,
    base_likelihood: draft.base_likelihood,
    rationale: draft.rationale.trim(),
    suggested_controls: lines(draft.suggested_controls),
    is_active: draft.is_active,
  };
}

/** The PATCH body: only what the admin changed, plus the version they saw. */
export function ruleUpdateFrom(rule: Rule, draft: RuleDraft): RuleUpdate {
  const body: RuleUpdate = { expected_version: rule.version };
  const name = draft.name.trim();
  if (name !== rule.name) body.name = name;
  if (draft.hazard !== rule.hazard.code) body.hazard = draft.hazard;
  const when = whenFrom(draft);
  if (!sameWhen(when, rule.when)) body.when = when;
  if (draft.base_severity !== rule.base_severity) body.base_severity = draft.base_severity;
  if (draft.base_likelihood !== rule.base_likelihood) body.base_likelihood = draft.base_likelihood;
  const rationale = draft.rationale.trim();
  if (rationale !== rule.rationale) body.rationale = rationale;
  const controls = lines(draft.suggested_controls);
  if (controls.join("\n") !== rule.suggested_controls.join("\n")) body.suggested_controls = controls;
  if (draft.is_active !== rule.is_active) body.is_active = draft.is_active;
  const reason = draft.reason.trim();
  if (reason) body.reason = reason;
  return body;
}

/**
 * Required fields left empty, in plain words, so the admin isn't shown a raw schema
 * error. Only "is it filled in": whether the rule makes sense stays with the server's
 * seed checks (ADR-055).
 */
export function missingFields(draft: RuleDraft, { creating }: { creating: boolean }): string[] {
  const missing: string[] = [];
  if (creating && !draft.code.trim()) missing.push("Enter a code, like R-HW-FUEL-02.");
  if (!draft.name.trim()) missing.push("Enter a name.");
  if (!draft.hazard) missing.push("Choose the hazard.");
  if (draft.activities_all.length === 0) missing.push("Tick at least one activity the job includes.");
  if (draft.partner === "any_of" && draft.activities_any.length === 0) {
    missing.push("Tick at least one partner activity, or choose another kind of second activity.");
  }
  if (draft.partner === "none" && draft.controls_missing_any.length === 0) {
    missing.push("Tick at least one safeguard check: without a second activity, the rule fires on a missing check.");
  }
  if (!draft.rationale.trim()) missing.push("Explain why the rule matters.");
  if (lines(draft.suggested_controls).length === 0) missing.push("Add at least one suggested control.");
  return missing;
}

export function hasRuleChanges(body: RuleUpdate): boolean {
  return Object.keys(body).some((key) => key !== "expected_version" && key !== "reason");
}

// ------------------------------------------------------------------ matrix form

export type MatrixDraft = {
  severity: SeverityLevel[];
  likelihood: LikelihoodLevel[];
  bands: Band[];
  reason: string;
};

export function matrixDraftFrom(matrix: Matrix): MatrixDraft {
  const byLevel = <T extends { level: number }>(items: T[]) => [...items].sort((a, b) => a.level - b.level);
  return {
    severity: byLevel(matrix.severity).map((item) => ({ ...item })),
    likelihood: byLevel(matrix.likelihood).map((item) => ({ ...item })),
    bands: RISK_LEVELS.map(
      (level) => ({ ...(matrix.bands.find((band) => band.level === level) ?? { level, min: 1, max: 1 }) }),
    ),
    reason: "",
  };
}

/** The whole matrix is sent (the server checks it as one): definitions, bands and the version. */
export function matrixUpdateFrom(matrix: Matrix, draft: MatrixDraft): MatrixUpdate {
  const trim = <T extends object>(item: T): T =>
    Object.fromEntries(Object.entries(item).map(([k, v]) => [k, typeof v === "string" ? v.trim() : v])) as T;
  const body: MatrixUpdate = {
    expected_version: matrix.version,
    severity: draft.severity.map(trim),
    likelihood: draft.likelihood.map(trim),
    bands: draft.bands.map((band) => ({ ...band })),
  };
  const reason = draft.reason.trim();
  if (reason) body.reason = reason;
  return body;
}

export type PreviewCell = { severity: number; likelihood: number; score: number; levels: RiskLevel[] };

/**
 * The 5x5 grid as the draft bands would band it, for the editor's preview only.
 * A cell with no level or two levels shows the problem before saving; the server
 * still decides (`matrix_problems`).
 */
export function previewCells(bands: Band[]): PreviewCell[] {
  return SCALE.flatMap((severity) =>
    SCALE.map((likelihood) => {
      const score = severity * likelihood;
      const levels = bands.filter((band) => band.min <= score && score <= band.max).map((band) => band.level);
      return { severity, likelihood, score, levels };
    }),
  );
}

// ------------------------------------------------------------------ queries

export const riskKeys = {
  all: ["risk"] as const,
  taxonomy: ["risk", "taxonomy"] as const,
  rules: (active: boolean | undefined) => ["risk", "rules", active ?? "all"] as const,
  rule: (id: string) => ["risk", "rule", id] as const,
  matrix: ["risk", "matrix"] as const,
};

export function useTaxonomy() {
  return useQuery({
    queryKey: riskKeys.taxonomy,
    queryFn: async () => unwrap(await api.GET("/risk/taxonomy")),
    staleTime: 5 * 60_000, // changes only when the seeds are reloaded
  });
}

export function useRules(active: boolean | undefined) {
  return useQuery({
    queryKey: riskKeys.rules(active),
    queryFn: async () => unwrap(await api.GET("/risk/rules", { params: { query: { active } } })),
  });
}

export function useRule(id: string) {
  return useQuery({
    queryKey: riskKeys.rule(id),
    queryFn: async () => unwrap(await api.GET("/risk/rules/{rule_id}", { params: { path: { rule_id: id } } })),
    retry: false,
  });
}

export function useMatrix() {
  return useQuery({
    queryKey: riskKeys.matrix,
    queryFn: async () => unwrap(await api.GET("/risk/matrix")),
  });
}

/**
 * After a change: show what the server saved at once (so a second edit sends the new
 * version, not a stale one), then refresh everything under "risk" (a matrix edit
 * changes every rule's level).
 */
function useRiskMutation<TInput, TOutput>(
  call: (input: TInput) => Promise<TOutput>,
  staleKey: readonly unknown[],
  savedKey: (saved: TOutput) => readonly unknown[],
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (saved) => {
      queryClient.setQueryData(savedKey(saved), saved);
      void queryClient.invalidateQueries({ queryKey: riskKeys.all, predicate: (q) => q.state.data !== saved });
    },
    onError: (error: Error & { status?: number }) => {
      // 409: another admin saved first. Load their version so this admin sees it.
      if (error.status === 409) void queryClient.invalidateQueries({ queryKey: staleKey });
    },
  });
}

export function useCreateRule() {
  return useRiskMutation(
    async (body: RuleCreate) => unwrap(await api.POST("/risk/rules", { body }), "Couldn't create the rule"),
    riskKeys.all,
    (rule) => riskKeys.rule(rule.id),
  );
}

export function useUpdateRule(id: string) {
  return useRiskMutation(
    async (body: RuleUpdate) =>
      unwrap(
        await api.PATCH("/risk/rules/{rule_id}", { params: { path: { rule_id: id } }, body }),
        "Couldn't save the rule",
      ),
    riskKeys.rule(id),
    () => riskKeys.rule(id),
  );
}

export function useUpdateMatrix() {
  return useRiskMutation(
    async (body: MatrixUpdate) => unwrap(await api.PUT("/risk/matrix", { body }), "Couldn't save the matrix"),
    riskKeys.matrix,
    () => riskKeys.matrix,
  );
}
