"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type components, unwrap } from "@/lib/api/client";

export type Assessment = components["schemas"]["AssessmentOut"];
export type AssessmentListItem = components["schemas"]["AssessmentListItemOut"];
export type AssessmentCreate = components["schemas"]["AssessmentCreate"];
export type AssessmentUpdate = components["schemas"]["AssessmentUpdate"];
export type JobActivity = components["schemas"]["JobActivityOut"];
export type ActivityIn = components["schemas"]["ActivityIn"];
export type Finding = components["schemas"]["FindingOut"];
export type FindingReviewIn = components["schemas"]["FindingReviewIn"];
export type Evidence = components["schemas"]["EvidenceOut"];
export type Permit = components["schemas"]["Permit"];
export type AssessmentStatus = components["schemas"]["AssessmentStatus"];
export type RunStatus = components["schemas"]["RunStatus"];
export type FindingSource = components["schemas"]["FindingSource"];
export type FindingReview = components["schemas"]["FindingReview"];
export type EvidenceStrength = components["schemas"]["EvidenceStrength"];
export type MappingMethod = components["schemas"]["MappingMethod"];
export type AssessmentEvent = components["schemas"]["AssessmentEventOut"];

export const STATUS_LABELS: Record<AssessmentStatus, string> = {
  draft: "Draft",
  in_review: "In review",
  reviewed: "Reviewed",
};

export const RUN_LABELS: Record<RunStatus, string> = {
  idle: "Not run",
  queued: "Queued",
  running: "Running",
  done: "Analysed",
  failed: "Run failed",
};

export const SOURCE_LABELS: Record<FindingSource, string> = {
  rule: "Rule",
  taxonomy: "Taxonomy hazard",
  ai_suggested: "AI-suggested",
};

export const REVIEW_LABELS: Record<FindingReview, string> = {
  pending: "Awaiting review",
  accepted: "Accepted",
  edited: "Edited",
  rejected: "Rejected",
};

export const STRENGTH_LABELS: Record<EvidenceStrength, string> = {
  strong: "Strong evidence",
  some: "Some evidence",
  none: "No evidence found",
};

export const METHOD_LABELS: Record<MappingMethod, string> = {
  exact: "exact name",
  synonym: "synonym",
  llm: "AI suggestion",
  manual: "chosen by you",
};

/** The seven steps of spec §10, in order. `id` is what goes in the URL. */
export const STEPS = [
  { id: "details", label: "Job details" },
  { id: "activities", label: "Activities" },
  { id: "controls", label: "Controls and permits" },
  { id: "run", label: "Run analysis" },
  { id: "findings", label: "Findings" },
  { id: "evidence", label: "Evidence" },
  { id: "review", label: "Review and sign off" },
] as const;
export type StepId = (typeof STEPS)[number]["id"];

export function stepFrom(value: string | null): StepId {
  return STEPS.some((s) => s.id === value) ? (value as StepId) : "details";
}

/** Where to open an assessment: the step that needs attention next. */
export function nextStep(a: Pick<Assessment, "status" | "run_status" | "activities">): StepId {
  if (a.status !== "draft") return "review";
  if (a.run_status === "done") return "findings";
  if (a.run_status !== "idle") return "run";
  return a.activities.length === 0 ? "activities" : "run";
}

export const isRunning = (status: RunStatus) => status === "queued" || status === "running";

// ------------------------------------------------------------------ activity lines

/** A line as the form edits it: what the server needs, plus the id to keep React keys stable. */
export type LineDraft = {
  key: string;
  raw_text: string;
  activity_code: string | null;
  confirmed: boolean;
  zone: string;
  start_time: string; // "YYYY-MM-DDTHH:mm" (datetime-local) or ""
  end_time: string;
  notes: string;
  /** Server text when loaded: editing it clears the mapping so the server maps it again. */
  saved_text: string | null;
};

let lineCounter = 0;
export function emptyLine(): LineDraft {
  lineCounter += 1;
  return {
    key: `new-${lineCounter}`,
    raw_text: "",
    activity_code: null,
    confirmed: false,
    zone: "",
    start_time: "",
    end_time: "",
    notes: "",
    saved_text: null,
  };
}

/** ISO timestamp → the value a datetime-local input shows, in the browser's time zone. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** datetime-local value → ISO with the browser's offset, or null when blank. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function lineDraftsFrom(lines: JobActivity[]): LineDraft[] {
  return lines.map((line) => ({
    key: line.id,
    raw_text: line.raw_text,
    activity_code: line.activity?.code ?? null,
    confirmed: line.mapping_confirmed,
    zone: line.zone ?? "",
    start_time: toLocalInput(line.start_time),
    end_time: toLocalInput(line.end_time),
    notes: line.notes,
    saved_text: line.raw_text,
  }));
}

/** The text changed: drop the old mapping so the server maps the new words. */
export function editLineText(line: LineDraft, text: string): LineDraft {
  const changed = line.saved_text === null || text.trim() !== line.saved_text.trim();
  return changed
    ? { ...line, raw_text: text, activity_code: null, confirmed: false }
    : { ...line, raw_text: text };
}

export function activitiesBody(lines: LineDraft[]): ActivityIn[] {
  return lines
    .filter((line) => line.raw_text.trim() !== "")
    .map((line) => ({
      raw_text: line.raw_text.trim(),
      activity_code: line.activity_code,
      confirmed: line.activity_code !== null && line.confirmed,
      zone: line.zone.trim() || null,
      start_time: fromLocalInput(line.start_time),
      end_time: fromLocalInput(line.end_time),
      notes: line.notes.trim(),
    }));
}

/** Problems the server would refuse anyway, said next to the form before saving. */
export function lineProblems(lines: LineDraft[]): string[] {
  const problems: string[] = [];
  lines.forEach((line, i) => {
    if (line.raw_text.trim() === "") return;
    const start = fromLocalInput(line.start_time);
    const end = fromLocalInput(line.end_time);
    if (start && end && end <= start) problems.push(`Line ${i + 1}: the end time must be after the start time.`);
  });
  return problems;
}

/** Why Run is not available yet, in the user's terms (mirrors the server's 422s). */
export function runBlockers(a: Assessment): string[] {
  const lines = a.activities;
  if (lines.length === 0) return ["Add the job's activities first."];
  const blockers: string[] = [];
  const unconfirmed = lines.filter((l) => l.activity !== null && !l.mapping_confirmed);
  if (unconfirmed.length > 0) {
    blockers.push(
      `Confirm the activity for ${unconfirmed.length === 1 ? "line" : "lines"} ${unconfirmed.map((l) => l.position + 1).join(", ")}.`,
    );
  }
  if (!lines.some((l) => l.activity !== null && l.mapping_confirmed) && unconfirmed.length === 0) {
    blockers.push("At least one line needs an activity from the catalogue.");
  }
  return blockers;
}

// ------------------------------------------------------------------ findings

export type RiskLevel = components["schemas"]["ScoreOut"]["level"];
const LEVELS: readonly string[] = ["Low", "Medium", "High", "Critical"];

/** The list's `highest_level` is a plain string in the API: accept only a known level. */
export function asLevel(value: string | null): RiskLevel | null {
  return value !== null && LEVELS.includes(value) ? (value as RiskLevel) : null;
}

/** Counts per matrix cell, by inherent score. Unscored findings are counted apart. */
export function matrixCounts(findings: Finding[]): { cells: Map<string, Finding[]>; unscored: Finding[] } {
  const cells = new Map<string, Finding[]>();
  const unscored: Finding[] = [];
  for (const f of findings) {
    if (f.inherent === null) {
      unscored.push(f);
      continue;
    }
    const key = `${f.inherent.severity}-${f.inherent.likelihood}`;
    cells.set(key, [...(cells.get(key) ?? []), f]);
  }
  return { cells, unscored };
}

type Check = { condition: string; status: string; detail: string };
type Pair = { anchor: string; partner: string; checks: Check[] };

/** `why_flagged` as plain lines. The shape depends on the source (see pipeline.py). */
export function whyLines(
  finding: Finding,
  lineLabel: (id: string) => string,
  controlName: (code: string) => string,
): string[] {
  const why = finding.why_flagged as {
    rule?: string;
    pairs?: Pair[];
    missing_controls?: string[];
    taxonomy?: { activity: string; hazard: string };
    ai_suggested?: { lines?: number[] };
  };
  const lines: string[] = [];
  if (finding.source === "rule") {
    lines.push(
      `Rule ${finding.rule_code ?? why.rule ?? ""}${finding.rule_version ? ` (version ${finding.rule_version})` : ""} fired.`,
    );
    for (const pair of why.pairs ?? []) {
      const checks = pair.checks.map(
        (c) =>
          `${c.condition === "same_zone" ? "same zone" : "same time"} ${c.status === "assumed" ? "assumed" : "met"}: ${c.detail}`,
      );
      lines.push(
        `${lineLabel(pair.anchor)} with ${lineLabel(pair.partner)}${checks.length ? `: ${checks.join("; ")}` : ""}.`,
      );
    }
    const missing = why.missing_controls ?? [];
    if (missing.length > 0) lines.push(`Safeguard check not confirmed: ${missing.map(controlName).join(", ")}.`);
  } else if (finding.source === "taxonomy") {
    lines.push("The activity catalogue lists this hazard for the activity. No interaction rule covers it, so it has no score.");
  } else {
    lines.push(
      "Suggested by the AI model, not by a rule. It starts at low confidence and is used only if a reviewer accepts it.",
    );
  }
  return lines;
}

/** "Line 2: Hot work on the tank roof" for a job activity id. */
export function lineLabeller(lines: JobActivity[]): (id: string) => string {
  const byId = new Map(lines.map((l) => [l.id, l]));
  return (id) => {
    const line = byId.get(id);
    return line ? `line ${line.position + 1} (${line.raw_text})` : "a removed line";
  };
}

// ------------------------------------------------------------------ audit trail

const ACTION_LABELS: Record<string, string> = {
  "assessment.created": "Created the assessment",
  "assessment.updated": "Changed the job details",
  "assessment.activities_updated": "Changed the activities",
  "assessment.run_requested": "Ran the analysis",
  "assessment.submitted": "Submitted for review",
  "assessment.signed_off": "Signed off",
};
const DECISION_LABELS: Record<string, string> = { accepted: "Accepted", edited: "Edited", rejected: "Rejected" };

/** One audit-log entry in words. Unknown actions are shown as they are, never hidden. */
export function eventLabel(event: AssessmentEvent, findingTitles: Map<string, string>): string {
  const changes = event.changes as Record<string, unknown>;
  const text = (key: string) => (typeof changes[key] === "string" && changes[key] ? (changes[key] as string) : null);
  if (event.action === "assessment.finding_reviewed") {
    const status = text("review_status");
    const verb = (status && DECISION_LABELS[status]) ?? "Reviewed";
    const title = event.finding_id ? findingTitles.get(event.finding_id) : undefined;
    const note = text("reviewer_note");
    return `${verb} the finding${title ? ` “${title}”` : ""}${note ? `: ${note}` : ""}`;
  }
  const label = ACTION_LABELS[event.action];
  if (!label) return event.action;
  if (event.action === "assessment.updated" && changes.findings_cleared) return `${label} (earlier findings cleared)`;
  if (event.action === "assessment.signed_off" && text("note")) return `${label}: ${text("note")}`;
  return label;
}

// ------------------------------------------------------------------ queries

export type AssessmentQuery = { status?: AssessmentStatus; mine?: boolean; limit: number; offset: number };

export const assessmentKeys = {
  all: ["assessments"] as const,
  list: (query: AssessmentQuery) => ["assessments", "list", query] as const,
  detail: (id: string) => ["assessments", "detail", id] as const,
};

const POLL_MS = 2000;

export function useAssessments(query: AssessmentQuery) {
  return useQuery({
    queryKey: assessmentKeys.list(query),
    queryFn: async () => unwrap(await api.GET("/assessments", { params: { query } })),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data?.items.some((a) => isRunning(a.run_status)) ? POLL_MS : false),
  });
}

export function useAssessment(id: string) {
  return useQuery({
    queryKey: assessmentKeys.detail(id),
    queryFn: async () =>
      unwrap(await api.GET("/assessments/{assessment_id}", { params: { path: { assessment_id: id } } })),
    // A run is a worker job (ADR-058): poll until it finishes.
    refetchInterval: (q) => (q.state.data && isRunning(q.state.data.run_status) ? POLL_MS : false),
    retry: false,
  });
}

/**
 * The IANA zone the user plans in (e.g. "Africa/Lagos"); findings explain times in it (ADR-070).
 * "Etc/Unknown" is what Intl reports when it can't tell; the API would refuse it.
 */
export function browserTimezone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return zone && zone !== "Etc/Unknown" ? zone : "UTC";
  } catch {
    return "UTC";
  }
}

export function useCreateAssessment() {
  const queryClient = useQueryClient();
  return useMutation({
    // The hook owns the timezone: every new assessment carries the author's (ADR-070).
    mutationFn: async (body: Omit<AssessmentCreate, "timezone">) =>
      unwrap(
        await api.POST("/assessments", { body: { ...body, timezone: browserTimezone() } }),
        "Couldn't create the assessment",
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(assessmentKeys.detail(saved.id), saved);
      void queryClient.invalidateQueries({ queryKey: [...assessmentKeys.all, "list"] });
    },
  });
}

/** Message for a 409: someone else changed the assessment, or its state moved on. */
export const STALE_MESSAGE =
  "This assessment changed since you opened it. The latest version is shown now; check it and try again.";

/**
 * Every change returns the whole assessment: show it at once, so the next change sends
 * the new version. A 409 (stale view or the state moved on) reloads it.
 */
function useAssessmentMutation<TInput>(id: string, call: (input: TInput) => Promise<Assessment>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (saved) => {
      queryClient.setQueryData(assessmentKeys.detail(id), saved);
      void queryClient.invalidateQueries({ queryKey: [...assessmentKeys.all, "list"] });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: assessmentKeys.detail(id) });
      }
    },
  });
}

const path = (id: string) => ({ path: { assessment_id: id } });

export function useUpdateAssessment(id: string) {
  return useAssessmentMutation(id, async (body: AssessmentUpdate) =>
    unwrap(await api.PATCH("/assessments/{assessment_id}", { params: path(id), body }), "Couldn't save"),
  );
}

export function useSaveActivities(id: string) {
  return useAssessmentMutation(id, async (body: { expected_version: number; activities: ActivityIn[] }) =>
    unwrap(
      await api.PUT("/assessments/{assessment_id}/activities", { params: path(id), body }),
      "Couldn't save the activities",
    ),
  );
}

export function useRunAnalysis(id: string) {
  return useAssessmentMutation(id, async (expected_version: number) =>
    unwrap(
      await api.POST("/assessments/{assessment_id}/run", { params: path(id), body: { expected_version } }),
      "Couldn't start the analysis",
    ),
  );
}

export function useSubmitAssessment(id: string) {
  return useAssessmentMutation(id, async (expected_version: number) =>
    unwrap(
      await api.POST("/assessments/{assessment_id}/submit", { params: path(id), body: { expected_version } }),
      "Couldn't submit for review",
    ),
  );
}

export function useReviewFinding(id: string) {
  return useAssessmentMutation(id, async ({ findingId, body }: { findingId: string; body: FindingReviewIn }) =>
    unwrap(
      await api.PATCH("/assessments/{assessment_id}/findings/{finding_id}", {
        params: { path: { assessment_id: id, finding_id: findingId } },
        body,
      }),
      "Couldn't save the review",
    ),
  );
}

export function useSignOff(id: string) {
  return useAssessmentMutation(id, async (body: { expected_version: number; note: string | null }) =>
    unwrap(
      await api.POST("/assessments/{assessment_id}/sign-off", { params: path(id), body }),
      "Couldn't sign off",
    ),
  );
}
