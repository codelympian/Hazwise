"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";
import { INCIDENT_TYPE_LABELS } from "@/lib/incidents";

export type IncidentAnalytics = components["schemas"]["IncidentAnalyticsOut"];

/** The Analytics page's filters, as kept in the URL (ADR-066). */
export type AnalyticsQuery = { site_id?: string; date_from?: string; date_to?: string };

/** The API returns at most this many factors (TOP_FACTORS in the backend). */
export const TOP_FACTORS = 10;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** Reads the filters from the URL; a malformed value is dropped, not sent. */
export function queryFrom(params: URLSearchParams): AnalyticsQuery {
  const query: AnalyticsQuery = {};
  const site = params.get("site_id");
  if (site && UUID.test(site)) query.site_id = site;
  for (const key of ["date_from", "date_to"] as const) {
    const value = params.get(key);
    if (value && DAY.test(value)) query[key] = value;
  }
  return query;
}

/** The server refuses a reversed range (422); say so before asking. */
export function rangeProblem(query: AnalyticsQuery): string | null {
  return query.date_from && query.date_to && query.date_to < query.date_from
    ? "The end date is before the start date."
    : null;
}

export function isDated(query: AnalyticsQuery): boolean {
  return Boolean(query.date_from || query.date_to);
}

/** "2024-Q3" → "Q3 ’24", short enough for twelve ticks on a narrow axis. */
export function quarterTick(quarter: string): string {
  const [year, q] = quarter.split("-");
  return `${q} ’${year.slice(2)}`;
}

/** "2024-Q3" → "Q3 2024", for tables and tooltips. */
export function quarterName(quarter: string): string {
  const [year, q] = quarter.split("-");
  return `${q} ${year}`;
}

function shorten(text: string, max: number): string {
  return text.length < max ? `${text}…` : `${text.slice(0, max - 1)}…`;
}

/**
 * Splits an axis label into lines of at most `max` characters, so a long factor
 * fits beside its bar. Past `maxLines` it ends with "…"; the full text is in the
 * tooltip and the table.
 */
export function wrapLabel(text: string, max: number, maxLines = 2): string[] {
  const lines: string[] = [];
  for (const raw of text.trim().split(/\s+/)) {
    const word = raw.length > max ? shorten(raw, max) : raw;
    const last = lines.at(-1);
    if (last !== undefined && last.length + 1 + word.length <= max) lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  if (lines.length <= maxLines) return lines;
  const kept = lines.slice(0, maxLines);
  kept[maxLines - 1] = shorten(kept[maxLines - 1], max);
  return kept;
}

export function typeRows(data: IncidentAnalytics): { label: string; count: number }[] {
  return data.by_type.map((t) => ({ label: INCIDENT_TYPE_LABELS[t.incident_type], count: t.count }));
}

function incidents(n: number): string {
  return `${n} ${n === 1 ? "incident" : "incidents"}`;
}

function have(n: number): string {
  return `${incidents(n)} ${n === 1 ? "has" : "have"}`;
}

/** What each chart leaves out, so nothing disappears silently (ADR-066). */
export function chartNotes(data: IncidentAnalytics, dated: boolean) {
  const unrated = [
    data.unrated_actual ? `${incidents(data.unrated_actual)} with no actual severity` : null,
    data.unrated_potential
      ? `${data.unrated_actual ? data.unrated_potential : incidents(data.unrated_potential)} with no potential severity`
      : null,
  ].filter(Boolean);
  const counting =
    "Each bar counts the incidents that name it. Factors are counted as written, so similar wording shows as separate bars.";
  return {
    page:
      dated && data.undated
        ? `${have(data.undated)} no date, so ${data.undated === 1 ? "it's" : "they're"} left out of every chart while a date range is set.`
        : null,
    overTime:
      !dated && data.undated
        ? `${have(data.undated)} no date, so ${data.undated === 1 ? "it isn't" : "they aren't"} on the timeline.`
        : null,
    byType: data.untyped ? `${have(data.untyped)} no type and ${data.untyped === 1 ? "isn't" : "aren't"} shown.` : null,
    severity: unrated.length ? `Not shown: ${unrated.join(", ")}.` : null,
    factors:
      data.distinct_factors > TOP_FACTORS
        ? `The ${TOP_FACTORS} most named of ${data.distinct_factors} factors. ${counting}`
        : `All ${data.distinct_factors} ${data.distinct_factors === 1 ? "factor" : "factors"}. ${counting}`,
  };
}

// ------------------------------------------------------------------ query

export const analyticsKeys = {
  // Under "incidents", so a correction in the library refreshes the charts too.
  incidents: (query: AnalyticsQuery) => ["incidents", "analytics", query] as const,
};

export function useIncidentAnalytics(query: AnalyticsQuery, enabled = true) {
  return useQuery({
    queryKey: analyticsKeys.incidents(query),
    queryFn: async () =>
      unwrap(await api.GET("/analytics/incidents", { params: { query } }), "Couldn't load the analytics"),
    placeholderData: keepPreviousData, // a filter change dims the old charts instead of flashing
    enabled,
  });
}
