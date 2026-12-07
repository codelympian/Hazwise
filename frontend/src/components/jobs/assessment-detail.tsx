"use client";

import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";

import { RiskDisclaimer } from "@/components/risk-disclaimer";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { type Assessment, STEPS, type StepId, stepFrom, useAssessment } from "@/lib/assessments";
import { type Matrix, type Taxonomy, useMatrix, useTaxonomy } from "@/lib/risk";
import { cn } from "@/lib/utils";

import { RunBadge, StatusBadge } from "./badges";
import { EvidenceStep, FindingsStep } from "./findings";
import { ReviewStep } from "./review-step";
import { RunStep } from "./run-step";
import { ActivitiesStep, ControlsStep, DetailsStep } from "./setup-steps";

export function AssessmentDetail({ id }: { id: string }) {
  const assessment = useAssessment(id);
  const taxonomy = useTaxonomy();
  const matrix = useMatrix();

  if (assessment.isPending || taxonomy.isPending) {
    return (
      <div role="status" className="flex flex-col gap-4" aria-busy="true" aria-label="Loading assessment">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (assessment.error || !assessment.data || !taxonomy.data) {
    const notFound = assessment.error instanceof ApiError && assessment.error.status === 404;
    return (
      <div className="flex flex-col items-start gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Assessment</h1>
        <p className="text-sm text-muted-foreground">
          {notFound
            ? "This assessment doesn't exist, or it belongs to another organization."
            : "Couldn't load this assessment."}
        </p>
        <Button variant="outline" size="sm" asChild>
          <Link href="/jobs">Back to Job Risk Analysis</Link>
        </Button>
      </div>
    );
  }
  return <AssessmentView assessment={assessment.data} taxonomy={taxonomy.data} matrix={matrix.data} />;
}

/** Whether a step has what it needs: shown in the stepper beside the label. */
function stepDone(step: StepId, a: Assessment): boolean {
  switch (step) {
    case "details":
      return a.title.trim() !== "";
    case "activities":
      return a.activities.length > 0 && a.activities.every((l) => l.activity === null || l.mapping_confirmed);
    case "controls":
      return a.controls_in_place.length > 0 || a.existing_controls.trim() !== "" || a.permits.length > 0;
    case "run":
    case "findings":
    case "evidence":
      return a.run_status === "done";
    case "review":
      return a.status === "reviewed";
  }
}

export function AssessmentView({
  assessment,
  taxonomy,
  matrix,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const step = stepFrom(params.get("step"));
  const index = STEPS.findIndex((s) => s.id === step);
  const heading = useRef<HTMLHeadingElement>(null);

  // Move focus to the new step's heading when the user changes step (not on first load).
  const previous = useRef(step);
  useEffect(() => {
    if (previous.current !== step) heading.current?.focus();
    previous.current = step;
  }, [step]);

  const href = (target: StepId) => `${pathname}?step=${target}`;
  const go = (target: StepId) => router.push(href(target), { scroll: false });

  const a = assessment;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3">
        <Link href="/jobs" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden /> Assessment history
        </Link>
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-xl font-semibold tracking-tight break-words">{a.title}</h1>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <StatusBadge status={a.status} />
            {a.status === "draft" && <RunBadge status={a.run_status} />}
            {a.site && <span>{a.site}</span>}
            <span>
              Created by {a.created_by?.full_name ?? "a former user"} on{" "}
              <time dateTime={a.created_at}>{a.created_at.slice(0, 10)}</time>
            </span>
          </div>
        </div>
      </div>

      <RiskDisclaimer />

      <nav aria-label="Assessment steps">
        <ol className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 lg:grid-cols-7">
          {STEPS.map((s, i) => {
            const current = s.id === step;
            const done = stepDone(s.id, a);
            return (
              <li key={s.id}>
                <Link
                  href={href(s.id)}
                  scroll={false}
                  aria-current={current ? "step" : undefined}
                  className={cn(
                    "flex h-full min-h-11 items-start gap-2 rounded-md border px-2.5 py-2 text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50",
                    current ? "border-primary bg-muted font-medium" : "border-border",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-5 shrink-0 items-center justify-center rounded-full border font-mono text-xs",
                      done && "border-primary bg-primary text-primary-foreground",
                    )}
                    aria-hidden
                  >
                    {done ? <Check className="size-3" /> : i + 1}
                  </span>
                  <span>
                    {s.label}
                    {done && <span className="sr-only"> (done)</span>}
                  </span>
                </Link>
              </li>
            );
          })}
        </ol>
      </nav>

      <section aria-labelledby="step-heading" className="flex flex-col gap-4 rounded-xl border p-4 sm:p-6">
        <h2 id="step-heading" ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
          <span className="text-muted-foreground">
            Step {index + 1} of {STEPS.length}:
          </span>{" "}
          {STEPS[index].label}
        </h2>
        {step === "details" && <DetailsStep key={a.version} assessment={a} onDone={() => go("activities")} />}
        {step === "activities" && (
          <ActivitiesStep key={a.version} assessment={a} taxonomy={taxonomy} onDone={() => go("controls")} />
        )}
        {step === "controls" && (
          <ControlsStep key={a.version} assessment={a} taxonomy={taxonomy} onDone={() => go("run")} />
        )}
        {step === "run" && <RunStep assessment={a} onSeeFindings={() => go("findings")} goTo={go} />}
        {step === "findings" && (
          <FindingsStep assessment={a} taxonomy={taxonomy} matrix={matrix} goTo={go} />
        )}
        {step === "evidence" && <EvidenceStep assessment={a} goTo={go} />}
        {step === "review" && <ReviewStep assessment={a} taxonomy={taxonomy} matrix={matrix} goTo={go} />}
      </section>

      <div className="flex justify-between gap-2">
        {index > 0 ? (
          <Button variant="outline" size="sm" asChild>
            <Link href={href(STEPS[index - 1].id)} scroll={false}>
              <ArrowLeft className="size-3.5" aria-hidden /> {STEPS[index - 1].label}
            </Link>
          </Button>
        ) : (
          <span />
        )}
        {index < STEPS.length - 1 && (
          <Button variant="outline" size="sm" asChild>
            <Link href={href(STEPS[index + 1].id)} scroll={false}>
              {STEPS[index + 1].label} <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </Button>
        )}
      </div>
    </div>
  );
}
