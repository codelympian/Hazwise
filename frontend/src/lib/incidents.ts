"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";

export type IncidentListItem = components["schemas"]["IncidentListItemOut"];
export type IncidentDetail = components["schemas"]["IncidentDetailOut"];
export type IncidentFilterOptions = components["schemas"]["IncidentFiltersOut"];
export type FieldEvidence = components["schemas"]["FieldEvidenceOut"];
export type IncidentType = components["schemas"]["IncidentType"];
export type ReviewStatus = components["schemas"]["ReviewStatus"];
export type IncidentSort = components["schemas"]["IncidentSort"];
export type SortOrder = components["schemas"]["SortOrder"];
export type Correction = components["schemas"]["IncidentCorrection"];
export type SimilarIncidents = components["schemas"]["SimilarIncidentsOut"];
export type Role = components["schemas"]["Role"];
export type ReviewFlag = { type: string; field?: string; [key: string]: unknown };

export const INCIDENT_TYPE_LABELS: Record<IncidentType, string> = {
  injury: "Injury",
  near_miss: "Near miss",
  property_damage: "Property damage",
  environmental: "Environmental",
  fire: "Fire",
  gas_release: "Gas release",
  other: "Other",
};

export const REVIEW_STATUS_LABELS: Record<ReviewStatus, string> = {
  unreviewed: "Unreviewed",
  verified: "Verified",
  corrected: "Corrected",
};

export const FIELD_LABELS: Record<string, string> = {
  incident_ref: "Incident ID",
  incident_date: "Incident date",
  site: "Site",
  department: "Department",
  activity: "Activity",
  equipment: "Equipment",
  incident_type: "Type",
  hazard_category: "Hazard category",
  summary: "Summary",
  actual_consequence: "Actual consequence",
  potential_consequence: "Potential consequence",
  actual_severity: "Actual severity",
  potential_severity: "Potential severity",
  contributing_factors: "Contributing factors",
  root_cause: "Root cause",
  unsafe_conditions: "Unsafe conditions",
  unsafe_acts: "Unsafe acts",
  lessons_learned: "Lessons learned",
};

/** The detail view's sections, in reading order. */
export const FIELD_GROUPS: { title: string; fields: (keyof Draft | "incident_ref" | "site")[] }[] = [
  {
    title: "What happened",
    fields: ["incident_ref", "incident_date", "site", "department", "activity", "equipment", "incident_type", "hazard_category", "summary"],
  },
  {
    title: "Consequences and severity",
    fields: ["actual_consequence", "potential_consequence", "actual_severity", "potential_severity"],
  },
  { title: "Causes", fields: ["contributing_factors", "root_cause", "unsafe_conditions", "unsafe_acts"] },
  { title: "Lessons", fields: ["lessons_learned"] },
];

const TEXT_FIELDS = [
  "department",
  "activity",
  "equipment",
  "hazard_category",
  "summary",
  "actual_consequence",
  "potential_consequence",
  "root_cause",
  "lessons_learned",
] as const;
const SEVERITY_FIELDS = ["actual_severity", "potential_severity"] as const;
const LIST_FIELDS = ["contributing_factors", "unsafe_conditions", "unsafe_acts"] as const;
export const LONG_TEXT_FIELDS = new Set<string>([
  "summary",
  "actual_consequence",
  "potential_consequence",
  "root_cause",
  "lessons_learned",
]);
export { LIST_FIELDS, SEVERITY_FIELDS, TEXT_FIELDS };

export function canReview(role: Role | undefined): boolean {
  return role === "reviewer" || role === "admin";
}

// ------------------------------------------------------------------ editing

/** The edit form's state: every value as the string an input holds. */
export type Draft = Record<(typeof TEXT_FIELDS)[number] | (typeof SEVERITY_FIELDS)[number] | (typeof LIST_FIELDS)[number], string> & {
  incident_date: string;
  incident_type: string;
  site_id: string;
  reason: string;
};

export function draftFrom(incident: IncidentDetail): Draft {
  const draft = {
    incident_date: incident.incident_date ?? "",
    incident_type: incident.incident_type ?? "",
    site_id: incident.site_id ?? "",
    reason: "",
  } as Draft;
  for (const name of TEXT_FIELDS) draft[name] = incident[name] ?? "";
  for (const name of SEVERITY_FIELDS) draft[name] = incident[name] === null ? "" : String(incident[name]);
  for (const name of LIST_FIELDS) draft[name] = incident[name].join("\n");
  return draft;
}

const lines = (text: string): string[] =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
const blankToNull = (text: string): string | null => text.trim() || null;
const fold = (text: string | null): string => (text ?? "").replace(/\s+/g, " ").trim().toLowerCase();

/** The PATCH body: only what the reviewer changed, plus the version they saw. */
export function correctionFrom(incident: IncidentDetail, draft: Draft): Correction {
  const body: Correction = { expected_updated_at: incident.updated_at };
  for (const name of TEXT_FIELDS) {
    const value = blankToNull(draft[name]);
    if (fold(value) !== fold(incident[name])) body[name] = value;
  }
  for (const name of SEVERITY_FIELDS) {
    const value = draft[name] === "" ? null : Number(draft[name]);
    if (value !== incident[name]) body[name] = value;
  }
  for (const name of LIST_FIELDS) {
    const value = lines(draft[name]);
    if (value.map(fold).join("\n") !== incident[name].map(fold).join("\n")) body[name] = value;
  }
  const date = blankToNull(draft.incident_date);
  if (date !== incident.incident_date) body.incident_date = date;
  const type = (blankToNull(draft.incident_type) as IncidentType | null) ?? null;
  if (type !== incident.incident_type) body.incident_type = type;
  const site = blankToNull(draft.site_id);
  if (site !== incident.site_id) body.site_id = site;
  const reason = blankToNull(draft.reason);
  if (reason) body.reason = reason;
  return body;
}

/** True if the body would change any value (more than the version and a reason). */
export function hasChanges(body: Correction): boolean {
  return Object.keys(body).some((key) => key !== "expected_updated_at" && key !== "reason");
}

// ------------------------------------------------------------------ explaining

const SOURCE_NAMES: Record<string, string> = { report: "the report", csv: "the incident log", reviewer: "a reviewer" };

function fieldName(field: unknown): string {
  return (FIELD_LABELS[String(field)] ?? String(field)).toLowerCase();
}

function shown(value: unknown): string {
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** A review flag in plain words. */
export function describeFlag(flag: ReviewFlag): string {
  if (flag.type === "source_conflict") {
    const kept = flag.kept as { value?: unknown; source?: string } | undefined;
    const other = flag.other as { value?: unknown; source?: string } | undefined;
    return (
      `Sources disagree on ${fieldName(flag.field)}: ` +
      `${SOURCE_NAMES[kept?.source ?? ""] ?? "one source"} says ${shown(kept?.value)}, ` +
      `${SOURCE_NAMES[other?.source ?? ""] ?? "another"} says ${shown(other?.value)}.`
    );
  }
  if (flag.type === "unmatched_site") {
    return `The site “${shown(flag.value)}” doesn't match any of your sites.`;
  }
  if (flag.type === "new_source_after_review") {
    return `A source added after review says ${fieldName(flag.field)} is ${shown(flag.value)}.`;
  }
  return `Needs review: ${flag.field ?? flag.type}.`;
}

/** Where a value came from, for the evidence column. */
export function evidenceLocation(evidence: Partial<FieldEvidence>): string {
  if (evidence.source === "reviewer") return "Corrected by a reviewer";
  if (evidence.source === "csv") {
    const row = evidence.row ? `, row ${evidence.row}` : "";
    return `Incident log${row}${evidence.column ? ` (${evidence.column})` : ""}`;
  }
  return evidence.page ? `Report, page ${evidence.page}` : "Report";
}

/** What a source's row number points to: a row of the incident log, or a section of a report holding several incidents (ADR-087). */
export function sourcePart(row: number | null, isCsv: boolean): string {
  if (row === null) return "";
  return isCsv ? `row ${row}` : `section ${row}`;
}

type ExtractionRun = Pick<
  IncidentDetail["extractions"][number],
  "provider" | "model" | "prompt_version" | "attempts" | "source_row" | "cost_usd"
>;

/** One line of an incident's extraction history. The model, prompt and cost come only with
 * technical details (ADR-090); without them the line says "AI extraction". */
export function extractionSummary(run: ExtractionRun): string {
  if (run.provider === "csv") return `imported from the incident log, row ${run.source_row}`;
  const how =
    run.model === null && run.prompt_version === null ? "AI extraction" : `${run.model ?? run.provider}, ${run.prompt_version}`;
  return [
    `${how}, ${run.attempts} attempt${run.attempts === 1 ? "" : "s"}`,
    run.source_row !== null && sourcePart(run.source_row, false),
    run.cost_usd !== null && `$${run.cost_usd.toFixed(4)}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

// ------------------------------------------------------------------ queries

export type IncidentQuery = NonNullable<paths["/incidents"]["get"]["parameters"]["query"]> & {
  offset: number;
  limit: number;
};

export const incidentKeys = {
  all: ["incidents"] as const,
  list: (query: IncidentQuery) => ["incidents", "list", query] as const,
  filters: ["incidents", "filters"] as const,
  detail: (id: string) => ["incidents", "detail", id] as const,
  similar: (id: string) => ["incidents", "similar", id] as const,
};

export function useIncidents(query: IncidentQuery) {
  return useQuery({
    queryKey: incidentKeys.list(query),
    queryFn: async () => unwrap(await api.GET("/incidents", { params: { query } })),
    placeholderData: keepPreviousData,
  });
}

export function useIncidentFilters() {
  return useQuery({
    queryKey: incidentKeys.filters,
    queryFn: async () => unwrap(await api.GET("/incidents/filters")),
    staleTime: 60_000,
  });
}

export function useIncident(id: string) {
  return useQuery({
    queryKey: incidentKeys.detail(id),
    queryFn: async () =>
      unwrap(await api.GET("/incidents/{incident_id}", { params: { path: { incident_id: id } } })),
    retry: false,
  });
}

export function useSimilarIncidents(id: string) {
  return useQuery({
    queryKey: incidentKeys.similar(id),
    queryFn: async () =>
      unwrap(await api.GET("/incidents/{incident_id}/similar", { params: { path: { incident_id: id } } })),
  });
}

/** After a review: show the server's version, refresh the lists, filters and matches. */
function useReviewMutation<TInput>(id: string, call: (input: TInput) => Promise<IncidentDetail>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (incident) => {
      queryClient.setQueryData(incidentKeys.detail(id), incident);
      void queryClient.invalidateQueries({ queryKey: incidentKeys.all, refetchType: "active" });
    },
    onError: (error: Error & { status?: number }) => {
      // 409: someone else changed it. Load their version so the reviewer sees it.
      if (error.status === 409) void queryClient.invalidateQueries({ queryKey: incidentKeys.detail(id) });
    },
  });
}

export function useCorrectIncident(id: string) {
  return useReviewMutation(id, async (body: Correction) =>
    unwrap(
      await api.PATCH("/incidents/{incident_id}", { params: { path: { incident_id: id } }, body }),
      "Couldn't save the correction",
    ),
  );
}

export function useVerifyIncident(id: string) {
  return useReviewMutation(id, async (expectedUpdatedAt: string) =>
    unwrap(
      await api.POST("/incidents/{incident_id}/verify", {
        params: { path: { incident_id: id } },
        body: { expected_updated_at: expectedUpdatedAt },
      }),
      "Couldn't verify the incident",
    ),
  );
}
