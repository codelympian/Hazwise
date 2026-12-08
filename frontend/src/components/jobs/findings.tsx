"use client";

import { ExternalLink } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";

import { LEVEL_TINT, RiskLevelBadge } from "@/components/risk/risk-level-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  type Assessment,
  type Evidence,
  type Finding,
  lineLabeller,
  matrixCounts,
  type StepId,
  whyLines,
} from "@/lib/assessments";
import { type Matrix, SCALE, type Taxonomy } from "@/lib/risk";
import { cn } from "@/lib/utils";

import { FindingReviewBadge, SourceBadge, StrengthBadge } from "./badges";

function NotAnalysed({ assessment, goTo }: { assessment: Assessment; goTo: (step: StepId) => void }) {
  return (
    <div className="flex flex-col items-start gap-2 text-sm">
      <p className="text-muted-foreground">
        {assessment.run_status === "queued" || assessment.run_status === "running"
          ? "The analysis is running. Findings appear here when it finishes."
          : "No findings yet: run the analysis first."}
      </p>
      <Button size="sm" variant="outline" onClick={() => goTo("run")}>
        Go to Run analysis
      </Button>
    </div>
  );
}

const analysed = (a: Assessment) => a.run_status === "done" || a.status !== "draft";

export function ScoreLine({ label, score }: { label: string; score: NonNullable<Finding["inherent"]> }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className="text-muted-foreground">{label}:</span>
      <RiskLevelBadge level={score.level} />
      <span className="font-mono text-xs">
        <abbr title="severity × likelihood" className="no-underline">
          S{score.severity} × L{score.likelihood}
        </abbr>{" "}
        = {score.score}
      </span>
    </span>
  );
}

/** One finding with everything spec §7.4 asks for. `children` holds the review controls. */
export function FindingCard({
  finding,
  assessment,
  taxonomy,
  headingLevel = 3,
  children,
}: {
  finding: Finding;
  assessment: Assessment;
  taxonomy: Taxonomy;
  headingLevel?: 3 | 4;
  children?: ReactNode;
}) {
  const f = finding;
  const label = lineLabeller(assessment.activities);
  const controls = new Map(taxonomy.controls.map((c) => [c.code, c.name]));
  const Heading = headingLevel === 3 ? "h3" : "h4";
  const headingId = `finding-${f.id}`;

  return (
    <article
      aria-labelledby={headingId}
      className="flex flex-col gap-3 rounded-lg border p-4 text-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Heading id={headingId} className="text-base font-semibold break-words">
            {f.title}
          </Heading>
          <div className="flex flex-wrap items-center gap-1.5">
            {f.inherent ? <RiskLevelBadge level={f.inherent.level} /> : <RiskLevelBadge level={null} />}
            <SourceBadge source={f.source} />
            <StrengthBadge strength={f.evidence_strength} />
            <Badge variant="outline" className="text-muted-foreground">
              Confidence: {f.confidence}
            </Badge>
            <FindingReviewBadge status={f.review_status} />
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-1">
        {f.inherent ? (
          <ScoreLine label="Inherent risk" score={f.inherent} />
        ) : (
          <p className="text-muted-foreground">
            No score: {f.source === "ai_suggested" ? "an AI suggestion" : "no interaction rule covers this hazard"}. A
            reviewer weighs it.
          </p>
        )}
        {f.residual && (
          <div>
            <ScoreLine label="Residual risk (set by the reviewer)" score={f.residual} />
            {f.residual_reason && <p className="text-muted-foreground">Reason: {f.residual_reason}</p>}
          </div>
        )}
      </div>

      <p className="whitespace-pre-wrap">{f.description}</p>

      <dl className="grid gap-x-4 gap-y-1.5 sm:grid-cols-[11rem_1fr]">
        <dt className="text-muted-foreground">Hazard</dt>
        <dd>{f.hazard?.name ?? "Not linked to a catalogue hazard"}</dd>
        <dt className="text-muted-foreground">Activities involved</dt>
        <dd>
          {f.activity_ids.length === 0 ? (
            "None recorded"
          ) : (
            <ul>
              {f.activity_ids.map((id) => (
                <li key={id}>{label(id).replace(/^line/, "Line")}</li>
              ))}
            </ul>
          )}
        </dd>
        {f.potential_consequences && (
          <>
            <dt className="text-muted-foreground">Potential consequences</dt>
            <dd>{f.potential_consequences}</dd>
          </>
        )}
        <dt className="text-muted-foreground">Existing controls</dt>
        <dd>{existingControls(assessment, controls)}</dd>
        {f.suggested_controls.length > 0 && (
          <>
            <dt className="text-muted-foreground">Proposed additional controls</dt>
            <dd>
              <ul className="list-inside list-disc">
                {f.suggested_controls.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
              <span className="text-xs text-muted-foreground">Proposed, not yet agreed.</span>
            </dd>
          </>
        )}
      </dl>

      <details className="rounded-md bg-muted/50 px-3 py-2">
        <summary className="cursor-pointer font-medium">Why it was flagged</summary>
        <ul className="mt-2 flex list-inside list-disc flex-col gap-1">
          {whyLines(f, label, (code) => controls.get(code) ?? code).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </details>

      {f.review_status !== "pending" && (f.reviewer_note || f.reviewed_by) && (
        <p className="text-muted-foreground">
          {REVIEW_VERB[f.review_status]} by {f.reviewed_by?.full_name ?? "a reviewer"}
          {f.reviewed_at && (
            <>
              {" "}
              on <time dateTime={f.reviewed_at}>{f.reviewed_at.slice(0, 10)}</time>
            </>
          )}
          {f.reviewer_note && `: ${f.reviewer_note}`}
        </p>
      )}
      {children}
    </article>
  );
}

/** The job's safeguard checks, other controls and permits, as one line (they apply to every finding). */
export function existingControls(assessment: Assessment, names: Map<string, string>): string {
  const parts = [
    ...assessment.controls_in_place.map((c) => names.get(c) ?? c),
    ...(assessment.existing_controls ? [assessment.existing_controls] : []),
    ...assessment.permits.map((p) => `${p.type}${p.reference ? ` (${p.reference})` : ""}`),
  ];
  return parts.length === 0 ? "None recorded" : parts.join("; ");
}

const REVIEW_VERB = { pending: "", accepted: "Accepted", edited: "Edited", rejected: "Rejected" } as const;

// ------------------------------------------------------------------ 5. findings

export function FindingsStep({
  assessment,
  taxonomy,
  matrix,
  goTo,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
  goTo: (step: StepId) => void;
}) {
  if (!analysed(assessment)) return <NotAnalysed assessment={assessment} goTo={goTo} />;
  const findings = assessment.findings;
  if (findings.length === 0) {
    return (
      <p className="text-sm">
        No rule fired and the catalogue lists no hazard for these activities. That does not mean the job is safe:
        check the activities are complete and matched, and assess the job as you normally would.
      </p>
    );
  }
  const ai = findings.filter((f) => f.source === "ai_suggested").length;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">
        {findings.length} {findings.length === 1 ? "finding" : "findings"}, highest risk first.
        {ai > 0 && ` ${ai} ${ai === 1 ? "is" : "are"} AI-suggested: not from a rule, and only used if a reviewer accepts.`}
      </p>
      <Tabs defaultValue="list">
        <TabsList aria-label="Findings view">
          <TabsTrigger value="list">List</TabsTrigger>
          <TabsTrigger value="matrix">Matrix view</TabsTrigger>
        </TabsList>
        <TabsContent value="list" className="flex flex-col gap-3 pt-2">
          {findings.map((f) => (
            <FindingCard key={f.id} finding={f} assessment={assessment} taxonomy={taxonomy} />
          ))}
        </TabsContent>
        <TabsContent value="matrix" className="pt-2">
          <FindingsMatrix findings={findings} matrix={matrix} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

/**
 * Findings on the 5×5 matrix by inherent risk. A real table (both headers announced
 * with each cell); every cell states its level in words beside the band colour; a cell
 * with findings is a button that lists them below.
 */
export function FindingsMatrix({ findings, matrix }: { findings: Finding[]; matrix: Matrix | undefined }) {
  const { cells, unscored } = matrixCounts(findings);
  const [selected, setSelected] = useState<string | null>(null);
  const label = (kind: "severity" | "likelihood", n: number) =>
    matrix?.[kind].find((item) => item.level === n)?.label ?? "";
  const levelAt = (s: number, l: number) =>
    matrix?.cells.find((c) => c.severity === s && c.likelihood === l)?.level ?? null;
  const [selS, selL] = selected ? selected.split("-").map(Number) : [0, 0];
  const chosen = selected ? (cells.get(selected) ?? []) : [];

  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[34rem] border-separate border-spacing-1 text-sm">
          <caption className="mb-2 text-left text-sm text-muted-foreground">
            Number of findings in each cell, by inherent risk. Choose a cell to list its findings.
          </caption>
          <thead>
            <tr>
              <td className="p-1 text-xs text-muted-foreground">
                <span className="sr-only">Severity by likelihood</span>
                <span aria-hidden>Severity ↓ · Likelihood →</span>
              </td>
              {SCALE.map((l) => (
                <th key={l} scope="col" className="p-1 text-left align-bottom text-xs font-medium">
                  <span className="font-mono">{l}</span> {label("likelihood", l)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {[...SCALE].reverse().map((s) => (
              <tr key={s}>
                <th scope="row" className="w-36 p-1 text-left text-xs font-medium">
                  <span className="font-mono">{s}</span> {label("severity", s)}
                </th>
                {SCALE.map((l) => {
                  const key = `${s}-${l}`;
                  const count = cells.get(key)?.length ?? 0;
                  const level = levelAt(s, l);
                  return (
                    <td key={l} className={cn("h-14 rounded-md p-0 align-top", level && LEVEL_TINT[level])}>
                      {count > 0 ? (
                        <button
                          type="button"
                          aria-pressed={selected === key}
                          onClick={() => setSelected(selected === key ? null : key)}
                          className={cn(
                            "flex size-full min-h-14 flex-col items-start rounded-md px-2 py-1 text-left outline-none hover:ring-2 hover:ring-foreground/40 focus-visible:ring-3 focus-visible:ring-ring",
                            selected === key && "ring-2 ring-foreground",
                          )}
                        >
                          <span className="text-base leading-tight font-semibold tabular-nums">
                            {count} <span className="sr-only">{count === 1 ? "finding" : "findings"},</span>
                          </span>
                          <span className="text-xs text-foreground/80">{level ?? "No band"}</span>
                        </button>
                      ) : (
                        <span className="block px-2 py-1 text-xs text-foreground/70">
                          <span className="sr-only">No findings, </span>
                          {level ?? ""}
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div aria-live="polite">
        {selected && (
          <div className="rounded-md border p-3 text-sm">
            <h3 className="font-medium">
              Severity {selS}, likelihood {selL}: {chosen.length} {chosen.length === 1 ? "finding" : "findings"}
            </h3>
            <ul className="mt-1 list-inside list-disc">
              {chosen.map((f) => (
                <li key={f.id}>
                  {f.title} <span className="text-muted-foreground">({f.hazard?.name ?? "no hazard"})</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {unscored.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Not on the matrix: {unscored.length} unscored {unscored.length === 1 ? "finding" : "findings"} (catalogue
          hazards without a rule, and AI suggestions). They are in the list view.
        </p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ 6. evidence

function EvidenceItem({ item }: { item: Evidence }) {
  const href =
    item.evidence_type === "incident" && item.incident_id
      ? `/incidents/${item.incident_id}`
      : item.document_id
        ? `/documents/${item.document_id}/view${item.page ? `?page=${item.page}` : ""}`
        : null;
  return (
    <li className="flex flex-col gap-1 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" className="font-mono">
          {item.ref}
        </Badge>
        <span className="text-xs text-muted-foreground">
          {item.evidence_type === "incident" ? "Past incident" : "Procedure or permit"}
          {item.page ? `, page ${item.page}` : ""}
        </span>
        {href ? (
          <Link href={href} className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline">
            {item.title}
            <ExternalLink className="size-3" aria-hidden />
          </Link>
        ) : (
          <span className="font-medium">{item.title}</span>
        )}
      </div>
      <p className="text-xs text-muted-foreground">Why it matched: {item.explanation}</p>
      {item.excerpt && (
        <blockquote className="border-l-2 pl-3 text-sm whitespace-pre-wrap text-foreground/90">{item.excerpt}</blockquote>
      )}
    </li>
  );
}

export function EvidenceStep({ assessment, goTo }: { assessment: Assessment; goTo: (step: StepId) => void }) {
  if (!analysed(assessment)) return <NotAnalysed assessment={assessment} goTo={goTo} />;
  if (assessment.findings.length === 0) {
    return <p className="text-sm text-muted-foreground">No findings, so no evidence to show.</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        For each finding: similar past incidents (matched by shared activity and hazard, and by wording) and relevant
        procedures, permits and JSAs. Refs like E1 are the ones the explanations cite. Evidence strength is computed
        from these matches, not judged by the AI.
      </p>
      {assessment.findings.map((f) => (
        <section key={f.id} aria-labelledby={`evidence-${f.id}`} className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={`evidence-${f.id}`} className="font-semibold">
              {f.title}
            </h3>
            {f.inherent && <RiskLevelBadge level={f.inherent.level} />}
            <StrengthBadge strength={f.evidence_strength} />
          </div>
          {f.evidence.length === 0 ? (
            <p className="text-sm text-muted-foreground">No similar incidents or procedures found.</p>
          ) : (
            <ul className="flex flex-col gap-2 text-sm">
              {f.evidence.map((item) => (
                <EvidenceItem key={item.ref} item={item} />
              ))}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}
