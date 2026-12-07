"use client";

import { ArrowLeft, Pencil } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import {
  canEditRisk,
  describeWhen,
  type Matrix,
  namesFrom,
  type Rule,
  type RuleUpdate,
  splitProblems,
  type Taxonomy,
  useMatrix,
  useRule,
  useTaxonomy,
  useUpdateRule,
} from "@/lib/risk";
import { useSession } from "@/lib/session";

import { RiskLevelBadge } from "./risk-level-badge";
import { RuleForm } from "./rule-form";
import { RuleStatusBadge } from "./rules-table";

export function RuleDetail({ id }: { id: string }) {
  const rule = useRule(id);
  const taxonomy = useTaxonomy();
  const matrix = useMatrix();
  const session = useSession();

  if (rule.isPending || taxonomy.isPending) {
    return (
      <div role="status" className="flex flex-col gap-4" aria-busy="true" aria-label="Loading rule">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (rule.error || !rule.data || !taxonomy.data) {
    const notFound = rule.error instanceof ApiError && rule.error.status === 404;
    return (
      <div className="flex flex-col items-start gap-3">
        <p className="text-sm text-muted-foreground">
          {notFound ? "This rule doesn't exist, or it belongs to another organization." : "Couldn't load this rule."}
        </p>
        <Button variant="outline" size="sm" asChild>
          <Link href="/risk-rules">Back to Risk Rules</Link>
        </Button>
      </div>
    );
  }
  return (
    <RuleView
      rule={rule.data}
      taxonomy={taxonomy.data}
      matrix={matrix.data}
      editable={canEditRisk(session.data?.user.role)}
    />
  );
}

export function RuleView({
  rule,
  taxonomy,
  matrix,
  editable,
}: {
  rule: Rule;
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
  editable: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const save = useUpdateRule(rule.id);
  const names = namesFrom(taxonomy);
  const formHeading = useRef<HTMLHeadingElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);

  // Move focus with the view: into the form when it opens, back to the button after.
  const wasEditing = useRef(false);
  useEffect(() => {
    if (editing) formHeading.current?.focus();
    else if (wasEditing.current) editButton.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  function close() {
    setProblems([]);
    setEditing(false);
  }

  function onSave(body: RuleUpdate) {
    setProblems([]);
    save.mutate(body, {
      onSuccess: () => {
        toast.success("Rule saved. The change is in the audit log.");
        close();
      },
      onError: (e) => {
        if (e instanceof ApiError && e.status === 422) {
          setProblems(splitProblems(e.message));
          return;
        }
        toast.error(
          e instanceof ApiError && e.status === 409
            ? "Another admin changed this rule while you were editing. Their version is shown now; make your change again."
            : e.message,
        );
        if (e instanceof ApiError && e.status === 409) close();
      },
    });
  }

  const label = (kind: "severity" | "likelihood", n: number) =>
    matrix?.[kind].find((item) => item.level === n)?.label ?? "";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Link href="/risk-rules" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden /> Risk Rules
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight">{rule.name}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <span className="font-mono">{rule.code}</span>
              <RiskLevelBadge level={rule.base_level} />
              <RuleStatusBadge active={rule.is_active} />
              <span>
                Version {rule.version} · updated <time dateTime={rule.updated_at}>{rule.updated_at.slice(0, 10)}</time>
              </span>
            </div>
          </div>
          {editable && !editing && (
            <Button ref={editButton} variant="outline" size="sm" onClick={() => setEditing(true)}>
              <Pencil className="size-3.5" aria-hidden /> Edit rule
            </Button>
          )}
        </div>
      </div>

      {editing ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              <h2 ref={formHeading} tabIndex={-1} className="outline-none">
                Edit rule
              </h2>
            </CardTitle>
            <CardDescription>
              Saved as version {rule.version + 1}. If another admin saves first, you&apos;ll see their version instead.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <RuleForm
              rule={rule}
              taxonomy={taxonomy}
              matrix={matrix}
              onSubmit={onSave}
              onCancel={close}
              saving={save.isPending}
              problems={problems}
            />
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>When it fires</h2>
              </CardTitle>
              <CardDescription>Checked against each job&apos;s activities and safeguard checks.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3 text-sm">
              <ul className="flex flex-col gap-1">
                {describeWhen(rule.when, names).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
              {(rule.when.conditions.same_zone || rule.when.conditions.time_overlap) && (
                <p className="text-xs text-muted-foreground">
                  A blank zone or time window counts as matching, and the finding says the condition was assumed.
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Risk before controls</h2>
              </CardTitle>
              <CardDescription>Hazard: {rule.hazard.name}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 text-sm">
              <p className="flex flex-wrap items-center gap-2">
                <span>
                  {`Severity × likelihood: ${rule.base_severity} ${label("severity", rule.base_severity)} × ${rule.base_likelihood} ${label("likelihood", rule.base_likelihood)} = ${rule.base_score}`}
                </span>
                <RiskLevelBadge level={rule.base_level} />
              </p>
              <p className="text-xs text-muted-foreground">The level comes from your organization&apos;s risk matrix.</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Why it matters</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              <p>{rule.rationale}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Suggested controls</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              <ul className="list-disc pl-5">
                {rule.suggested_controls.map((control) => (
                  <li key={control}>{control}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
