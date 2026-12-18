"use client";

import { ArrowLeft, CheckCircle2, Flag, Pencil } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { SyntheticBadge } from "@/components/documents/badges";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { DOC_TYPE_LABELS } from "@/lib/documents";
import {
  canReview,
  type Correction,
  describeFlag,
  FIELD_LABELS,
  INCIDENT_TYPE_LABELS,
  type IncidentDetail as Incident,
  type ReviewFlag,
  sourcePart,
  useCorrectIncident,
  useIncident,
  useIncidentFilters,
  useVerifyIncident,
} from "@/lib/incidents";
import { useSession } from "@/lib/session";

import { ReviewStatusBadge } from "./badges";
import { IncidentEditForm } from "./incident-edit-form";
import { IncidentFields } from "./incident-fields";
import { SimilarIncidents } from "./similar-incidents";

const ACTION_STATUS: Record<string, string> = { open: "Open", in_progress: "In progress", closed: "Closed" };

function day(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 10) : "";
}

function historyText(event: Incident["history"][number]): string {
  const who = event.actor_name ?? "Someone";
  if (event.action === "incident.verified") return `${who} verified the values`;
  const fields = Object.keys(event.after ?? {})
    .filter((key) => key !== "reason")
    .map((key) => (key === "site_id" ? "site" : (FIELD_LABELS[key] ?? key).toLowerCase()));
  return `${who} corrected ${fields.join(", ") || "values"}`;
}

export function IncidentDetail({ id }: { id: string }) {
  const { data: incident, isPending, error, refetch } = useIncident(id);
  const session = useSession();
  const reviewer = canReview(session.data?.user.role);

  if (isPending) {
    return (
      <div role="status" className="flex flex-col gap-4" aria-busy="true" aria-label="Loading incident">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (error || !incident) {
    return (
      <LoadError
        what="this incident"
        error={error}
        onRetry={() => void refetch()}
        notFound={{
          text: "This incident doesn't exist, or it belongs to another organization.",
          back: "/incidents",
          backLabel: "Back to the Incident Library",
        }}
      />
    );
  }
  return <IncidentView incident={incident} reviewer={reviewer} />;
}

function IncidentView({ incident, reviewer }: { incident: Incident; reviewer: boolean }) {
  const [editing, setEditing] = useState(false);
  const correct = useCorrectIncident(incident.id);
  const verify = useVerifyIncident(incident.id);
  const sites = useIncidentFilters();
  const formHeading = useRef<HTMLHeadingElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const flags = incident.review_flags as ReviewFlag[];
  const canVerify = incident.review_status === "unreviewed" || flags.length > 0;

  // Move focus with the view: into the form when it opens, back to the button after.
  const wasEditing = useRef(false);
  useEffect(() => {
    if (editing) formHeading.current?.focus();
    else if (wasEditing.current) editButton.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  function onSave(body: Correction) {
    correct.mutate(body, {
      onSuccess: () => {
        toast.success("Corrections saved. The extracted values are kept in the evidence column.");
        setEditing(false);
      },
      onError: (e) => {
        toast.error(e.message);
        if (e instanceof ApiError && e.status === 409) setEditing(false);
      },
    });
  }

  function onVerify() {
    verify.mutate(incident.updated_at, {
      onSuccess: () => toast.success(flags.length > 0 ? "Verified. Its review flags are cleared." : "Verified."),
      onError: (e) => toast.error(e.message),
    });
  }

  const facts = [
    incident.incident_ref,
    incident.incident_type && INCIDENT_TYPE_LABELS[incident.incident_type],
    incident.incident_date,
    incident.site,
  ].filter(Boolean);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Link href="/incidents" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden /> Incident Library
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight">{incident.title}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <ReviewStatusBadge status={incident.review_status} />
              <span>{facts.join(" · ")}</span>
              {incident.is_synthetic && <SyntheticBadge />}
            </div>
            {incident.reviewed_by && (
              <p className="text-xs text-muted-foreground">
                Last reviewed by {incident.reviewed_by.full_name} on {day(incident.reviewed_at)}
              </p>
            )}
          </div>
          {reviewer && !editing && (
            <div className="flex gap-2">
              <Button ref={editButton} variant="outline" size="sm" onClick={() => setEditing(true)}>
                <Pencil className="size-3.5" aria-hidden /> Correct values
              </Button>
              {canVerify && (
                <Button size="sm" onClick={onVerify} disabled={verify.isPending}>
                  <CheckCircle2 className="size-3.5" aria-hidden /> {verify.isPending ? "Verifying…" : "Verify"}
                </Button>
              )}
            </div>
          )}
        </div>
      </div>

      {flags.length > 0 && (
        <Alert>
          <Flag aria-hidden />
          <AlertTitle>
            {flags.length === 1 ? "1 thing needs a reviewer's decision" : `${flags.length} things need a reviewer's decision`}
          </AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {flags.map((flag, i) => (
                <li key={i}>{describeFlag(flag)}</li>
              ))}
            </ul>
            {reviewer && (
              <p className="mt-1">Correct the value, or verify the incident if the current values are right.</p>
            )}
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              <h2 ref={formHeading} tabIndex={-1} className="outline-none">
                {editing ? "Correct values" : "Extracted values"}
              </h2>
            </CardTitle>
            <CardDescription>
              {editing
                ? "Change only what's wrong. The extracted values are kept, and the change is recorded in the audit log."
                : "Each value shows its source and a confidence computed by rule: high when the quote is in the document and states the value, medium when the value was inferred from it, low when no quote was found."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {editing ? (
              <IncidentEditForm
                incident={incident}
                sites={sites.data?.sites ?? []}
                onSubmit={onSave}
                onCancel={() => setEditing(false)}
                saving={correct.isPending}
              />
            ) : (
              <IncidentFields incident={incident} />
            )}
          </CardContent>
        </Card>

        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Similar incidents</h2>
              </CardTitle>
              <CardDescription>Matched on activity, hazard, equipment, type, factors and description.</CardDescription>
            </CardHeader>
            <CardContent>
              <SimilarIncidents id={incident.id} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Sources</h2>
              </CardTitle>
            </CardHeader>
            <CardContent>
              {incident.sources.length === 0 ? (
                <p className="text-sm text-muted-foreground">No linked documents.</p>
              ) : (
                <ul className="flex flex-col gap-2 text-sm">
                  {incident.sources.map((source) => (
                    <li key={`${source.document_id}-${source.csv_row ?? ""}`}>
                      <Link href={`/documents/${source.document_id}`} className="font-medium hover:underline">
                        {source.title ?? source.filename}
                      </Link>
                      <p className="text-xs text-muted-foreground">
                        {DOC_TYPE_LABELS[source.doc_type]}
                        {source.csv_row !== null && ` · ${sourcePart(source.csv_row, source.file_type === "csv")}`} · <span className="font-mono">{source.filename}</span>
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Corrective actions</h2>
              </CardTitle>
            </CardHeader>
            <CardContent>
              {incident.corrective_actions.length === 0 ? (
                <p className="text-sm text-muted-foreground">None recorded.</p>
              ) : (
                <ul className="flex flex-col gap-3 text-sm">
                  {incident.corrective_actions.map((action) => (
                    <li key={action.id}>
                      <p>{action.description}</p>
                      <p className="text-xs text-muted-foreground">
                        {[
                          action.action_ref,
                          action.owner && `Owner: ${action.owner}`,
                          action.due_date && `Due ${action.due_date}`,
                          action.status ? ACTION_STATUS[action.status] : "Status not stated",
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                <h2>Review history</h2>
              </CardTitle>
              <CardDescription>From the audit log.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              {incident.history.length === 0 ? (
                <p className="text-sm text-muted-foreground">Not reviewed yet.</p>
              ) : (
                <ol className="flex flex-col gap-2 text-sm">
                  {incident.history.map((event, i) => (
                    <li key={i}>
                      <p>{historyText(event)}</p>
                      <p className="text-xs text-muted-foreground">
                        <time dateTime={event.created_at}>{day(event.created_at)}</time>
                        {event.reason && ` · “${event.reason}”`}
                      </p>
                    </li>
                  ))}
                </ol>
              )}
              <details className="text-sm">
                <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                  Extraction history ({incident.extractions.length})
                </summary>
                <ol className="mt-2 flex flex-col gap-2">
                  {incident.extractions.map((extraction) => (
                    <li key={extraction.id} className="text-xs text-muted-foreground">
                      <span className={extraction.status === "failed" ? "text-destructive" : "text-foreground"}>
                        {extraction.status === "failed" ? "Failed" : "Succeeded"}
                      </span>{" "}
                      · {day(extraction.created_at)} ·{" "}
                      {extraction.provider === "csv"
                        ? `imported from the incident log, row ${extraction.source_row}`
                        : `${extraction.model ?? extraction.provider}, ${extraction.prompt_version}, ${extraction.attempts} attempt${extraction.attempts === 1 ? "" : "s"}`}
                      {extraction.provider !== "csv" && extraction.source_row !== null && ` · ${sourcePart(extraction.source_row, false)}`}
                      {extraction.cost_usd !== null && ` · $${extraction.cost_usd.toFixed(4)}`}
                      {extraction.error && <span className="block text-destructive">{extraction.error}</span>}
                    </li>
                  ))}
                </ol>
              </details>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
