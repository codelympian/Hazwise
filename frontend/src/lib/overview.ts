"use client";

import { useQuery } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";
import type { Role } from "@/lib/incidents";
import { canEditRisk } from "@/lib/risk";

export type Overview = components["schemas"]["OverviewOut"];
export type AttentionAssessment = components["schemas"]["AttentionAssessmentOut"];
export type OverviewIncident = components["schemas"]["OverviewIncidentOut"];

export type QuickAction = { label: string; href: string; detail: string };

/**
 * The actions this user's role can take (ADR-067): no button that leads to a
 * refusal. Every role can upload, ask and start an assessment; reviewers also get
 * the review queue (first, as it's their main job), admins the risk rules.
 */
export function quickActions(role: Role | undefined, overview: Overview): QuickAction[] {
  const actions: QuickAction[] = [];
  if (overview.can_review) {
    const n = overview.awaiting_review;
    actions.push({
      label: "Review assessments",
      href: "/jobs?status=in_review",
      detail: n ? `${n} awaiting your review` : "Nothing awaiting your review",
    });
  }
  actions.push(
    { label: "Upload documents", href: "/documents", detail: "Reports, procedures, incident logs" },
    { label: "New job risk analysis", href: "/jobs/new", detail: "Check a planned job before work starts" },
    { label: "Ask the HSE Assistant", href: "/assistant", detail: "Answers with citations from your documents" },
  );
  if (canEditRisk(role)) {
    actions.push({ label: "Manage risk rules", href: "/risk-rules", detail: "Rules, matrix and taxonomy" });
  }
  return actions;
}

/** "2 Critical, 1 High": the open High and Critical findings, biggest first. */
export function attentionCounts(a: Pick<AttentionAssessment, "critical" | "high">): string {
  return [a.critical ? `${a.critical} Critical` : null, a.high ? `${a.high} High` : null].filter(Boolean).join(", ");
}

/** Documents still queued or being processed. */
export function inProgress(overview: Overview): number {
  return overview.documents.uploaded + overview.documents.processing;
}

export const overviewKey = ["overview"] as const;

export function useOverview() {
  return useQuery({
    queryKey: overviewKey,
    queryFn: async () => unwrap(await api.GET("/overview"), "Couldn't load the overview"),
    // While documents are processing, keep the counts moving; stop once they're done.
    refetchInterval: (query) => (query.state.data && inProgress(query.state.data) > 0 ? 5_000 : false),
  });
}
