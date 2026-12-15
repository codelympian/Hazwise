"use client";

import { LoaderCircle, Play, RotateCcw } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { type Assessment, isRunning, runBlockers, type StepId, useRunAnalysis } from "@/lib/assessments";

import { failure, LockedNote } from "./setup-steps";

export function RunStep({
  assessment,
  onSeeFindings,
  goTo,
}: {
  assessment: Assessment;
  onSeeFindings: () => void;
  goTo: (step: StepId) => void;
}) {
  const run = useRunAnalysis(assessment.id);
  const a = assessment;
  const blockers = a.status === "draft" ? runBlockers(a) : [];
  const confirmed = a.activities.filter((l) => l.activity !== null && l.mapping_confirmed).length;
  const outside = a.activities.filter((l) => l.activity === null).length;
  const running = isRunning(a.run_status);

  function start() {
    run.mutate(a.version, {
      onError: (e) => {
        // 503: the queue is down; the run is marked failed and the page shows why.
        toast.error(e instanceof ApiError && e.status === 503 ? e.message : failure(e));
      },
    });
  }

  return (
    <div className="flex max-w-3xl flex-col gap-4 text-sm">
      <p className="text-muted-foreground">
        The analysis runs in this order: the activity catalogue&apos;s hazards, then the interaction rules (activities,
        zones, time windows and safeguard checks), then similar past incidents and procedures for each finding, then
        one AI call that explains the findings from that evidence only and may suggest extra risks for a reviewer.
        Scores come from your organization&apos;s risk matrix, never from the AI.
      </p>

      <ul className="flex flex-col gap-1">
        <li>
          {confirmed} {confirmed === 1 ? "activity" : "activities"} confirmed for the rules
          {outside > 0 && `, ${outside} not in the catalogue (not analysed)`}.
        </li>
        <li>
          {a.controls_in_place.length} safeguard {a.controls_in_place.length === 1 ? "check" : "checks"} confirmed,{" "}
          {a.permits.length} {a.permits.length === 1 ? "permit" : "permits"} listed.
        </li>
      </ul>

      {blockers.length > 0 && (
        <div className="flex flex-col items-start gap-2 rounded-md border border-warning-foreground/30 bg-warning px-3 py-2 text-warning-foreground">
          <p className="font-medium">Before you can run the analysis:</p>
          <ul className="list-inside list-disc">
            {blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
          <Button size="sm" variant="outline" onClick={() => goTo("activities")}>
            Go to activities
          </Button>
        </div>
      )}

      <div role="status" aria-live="polite" className="flex flex-col gap-2">
        {running && (
          <p className="flex items-center gap-2 font-medium">
            <LoaderCircle className="size-4 motion-safe:animate-spin" aria-hidden />
            {a.run_status === "queued" ? "Waiting for the analysis to start…" : "Analysing…"} This page updates by
            itself.
          </p>
        )}
        {a.run_status === "failed" && (
          <div className="rounded-md border border-destructive/30 px-3 py-2 text-destructive">
            <p className="font-medium">The analysis failed.</p>
            <p>{a.run_error ?? "No reason was recorded."}</p>
          </div>
        )}
        {a.run_status === "done" && (
          <div className="flex flex-col items-start gap-2">
            <p>
              <span className="font-medium">
                Analysed{" "}
                {a.analysed_at && <time dateTime={a.analysed_at}>{new Date(a.analysed_at).toLocaleString()}</time>}.
              </span>{" "}
              {a.findings.length} {a.findings.length === 1 ? "finding" : "findings"}.
            </p>
            {a.explanation_error && (
              <p className="text-warning-foreground">
                The AI explanations weren&apos;t available ({a.explanation_error}). Each finding shows its rule&apos;s
                rationale instead.
              </p>
            )}
            {/* Usage is sent to admins only (ADR-075). */}
            {a.usage && (
              <p className="text-xs text-muted-foreground">
                {a.llm_model ? `Model ${a.llm_model}, prompt ${a.prompt_version ?? "unknown"}. ` : ""}
                {a.usage.input_tokens + a.usage.output_tokens} tokens, ${a.usage.cost_usd}.
              </p>
            )}
            <Button size="sm" onClick={onSeeFindings}>
              See the findings
            </Button>
          </div>
        )}
      </div>

      {a.status === "draft" ? (
        a.permissions.can_edit || running ? (
          <div className="flex flex-wrap items-center gap-2 border-t pt-4">
            <Button onClick={start} disabled={!a.permissions.can_run || run.isPending || running}>
              {a.run_status === "idle" ? (
                <Play className="size-3.5" aria-hidden />
              ) : (
                <RotateCcw className="size-3.5" aria-hidden />
              )}
              {run.isPending
                ? "Starting…"
                : a.run_status === "idle"
                  ? "Run analysis"
                  : a.run_status === "failed"
                    ? "Try again"
                    : "Run again"}
            </Button>
            {a.run_status === "done" && (
              <span className="text-xs text-muted-foreground">Running again replaces the current findings.</span>
            )}
          </div>
        ) : (
          <LockedNote assessment={a} />
        )
      ) : (
        <p className="text-muted-foreground">Submitted for review: the analysis can&apos;t be run again.</p>
      )}
    </div>
  );
}
