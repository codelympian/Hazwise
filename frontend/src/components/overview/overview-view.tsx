"use client";

import { ArrowRight, CircleAlert, Loader2, Upload } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useId } from "react";

import { SyntheticBadge } from "@/components/documents/badges";
import { StatusBadge } from "@/components/jobs/badges";
import { RiskLevelBadge } from "@/components/risk/risk-level-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { INCIDENT_TYPE_LABELS } from "@/lib/incidents";
import {
  type AttentionAssessment,
  attentionCounts,
  inProgress,
  type Overview,
  type OverviewIncident,
  quickActions,
  useOverview,
} from "@/lib/overview";
import { useSession } from "@/lib/session";

/** The Overview page (ADR-067): what to do next, and what needs attention, in one request. */
export function OverviewView() {
  const session = useSession();
  const { data, isPending, isError, refetch } = useOverview();

  if (isError) {
    return (
      <div className="flex items-center justify-between gap-3 rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive">
        Couldn&apos;t load the overview.
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          Retry
        </Button>
      </div>
    );
  }
  if (isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Loading the overview" className="flex flex-col gap-6">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-16" />
          ))}
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-32" />
          ))}
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-72" />
          <Skeleton className="h-72" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Quick actions">
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {quickActions(session.data?.user.role, data).map((action) => (
            <li key={action.href}>
              <Link
                href={action.href}
                className="group flex h-full items-start justify-between gap-2 rounded-lg border bg-card px-4 py-3 transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                <span className="flex flex-col gap-0.5">
                  <span className="text-sm font-medium">{action.label}</span>
                  <span className="text-xs text-muted-foreground">{action.detail}</span>
                </span>
                <ArrowRight className="mt-0.5 size-4 shrink-0 text-muted-foreground group-hover:text-foreground" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      </nav>

      {data.documents.total === 0 && <GettingStarted />}

      <div className="grid gap-4 sm:grid-cols-3">
        <DocumentsTile data={data} />
        <Tile title="Incidents" value={data.incidents_total}>
          <p className="text-xs text-muted-foreground">Extracted from reports and incident logs.</p>
          <TileLink href="/analytics">See the trends</TileLink>
        </Tile>
        <Tile title="Needs attention" value={data.attention_total}>
          <p className="text-xs text-muted-foreground">Open assessments with a High or Critical finding.</p>
          <TileLink href="/jobs">Job Risk Analysis</TileLink>
        </Tile>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <AttentionList data={data} />
        <RecentIncidents data={data} />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ tiles

function Tile({ title, value, children }: { title: string; value: number; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1.5 rounded-lg border bg-card p-4">
      <h2 id={id} className="text-sm text-muted-foreground">
        {title}
      </h2>
      <p className="text-2xl font-semibold">{value}</p>
      {children}
    </section>
  );
}

function TileLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="mt-auto inline-flex w-fit items-center gap-1 pt-1 text-xs font-medium hover:underline">
      {children}
      <ArrowRight className="size-3" aria-hidden />
    </Link>
  );
}

function DocumentsTile({ data }: { data: Overview }) {
  const busy = inProgress(data);
  return (
    <Tile title="Documents" value={data.documents.total}>
      <ul className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
        <li>{data.documents.ready} ready</li>
        {data.documents.failed > 0 && (
          <li className="inline-flex items-center gap-1 text-destructive">
            <CircleAlert className="size-3" aria-hidden />
            {data.documents.failed} failed
          </li>
        )}
      </ul>
      {busy > 0 && (
        // A status region, so a screen reader hears the count change as processing finishes.
        <p role="status" className="inline-flex items-center gap-1.5 text-xs text-info">
          <Loader2 className="size-3 animate-spin motion-reduce:animate-none" aria-hidden />
          {busy} still processing. This page updates on its own.
        </p>
      )}
      <TileLink href="/documents">Documents</TileLink>
    </Tile>
  );
}

function GettingStarted() {
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-dashed p-6 sm:flex-row sm:items-center">
      <Upload className="size-5 shrink-0 text-muted-foreground" aria-hidden />
      <div className="flex-1">
        <p className="text-sm font-medium">Start by uploading documents</p>
        <p className="text-sm text-muted-foreground">
          Procedures, incident reports and incident logs. Once they&apos;re processed, the assistant can cite them and
          incidents appear here.
        </p>
      </div>
      <Button asChild size="sm">
        <Link href="/documents">Upload documents</Link>
      </Button>
    </div>
  );
}

// ------------------------------------------------------------------ lists

function ListSection({ title, children, footer }: { title: string; children: ReactNode; footer?: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col rounded-lg border bg-card">
      <h2 id={id} className="border-b px-4 py-3 text-sm font-semibold">
        {title}
      </h2>
      <div className="flex-1 px-4">{children}</div>
      {footer && <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-4 py-2.5 text-xs">{footer}</div>}
    </section>
  );
}

function AttentionList({ data }: { data: Overview }) {
  const hidden = data.attention_total > data.attention.length;
  return (
    <ListSection
      title="Assessments needing attention"
      footer={
        <>
          {hidden && (
            <span className="text-muted-foreground">
              Showing {data.attention.length} of {data.attention_total}.
            </span>
          )}
          <TileLink href="/jobs">All assessments</TileLink>
        </>
      }
    >
      {data.attention.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No open assessment has a High or Critical finding.</p>
      ) : (
        <ul className="divide-y">
          {data.attention.map((a) => (
            <AttentionItem key={a.id} a={a} />
          ))}
        </ul>
      )}
    </ListSection>
  );
}

function AttentionItem({ a }: { a: AttentionAssessment }) {
  const pending = a.pending_count;
  return (
    <li className="flex flex-col gap-1 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <RiskLevelBadge level={a.highest_level} />
        <Link href={`/jobs/${a.id}`} className="min-w-0 font-medium break-words hover:underline">
          {a.title}
        </Link>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <StatusBadge status={a.status} />
        <span className="text-foreground">{attentionCounts(a)}</span>
        {pending > 0 && (
          <span>
            {pending} {pending === 1 ? "finding" : "findings"} to review
          </span>
        )}
        {a.site && <span>{a.site}</span>}
        {a.created_by && <span>{a.created_by.full_name}</span>}
        <span className="tabular-nums">{a.created_at.slice(0, 10)}</span>
      </div>
    </li>
  );
}

function severityText(i: OverviewIncident): string | null {
  const parts = [
    i.actual_severity !== null ? `${i.actual_severity} actual` : null,
    i.potential_severity !== null ? `${i.potential_severity} potential` : null,
  ].filter(Boolean);
  return parts.length ? `Severity ${parts.join(", ")}` : null;
}

function RecentIncidents({ data }: { data: Overview }) {
  return (
    <ListSection
      title="Recent incidents"
      footer={<TileLink href="/incidents">Incident Library ({data.incidents_total})</TileLink>}
    >
      {data.recent_incidents.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">
          No incidents yet. They&apos;re extracted from uploaded incident reports and logs.
        </p>
      ) : (
        <ul className="divide-y">
          {data.recent_incidents.map((i) => {
            const severity = severityText(i);
            return (
              <li key={i.id} className="flex flex-col gap-1 py-3">
                <Link href={`/incidents/${i.id}`} className="font-medium break-words hover:underline">
                  {i.title}
                </Link>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  {i.incident_ref && <span className="font-mono">{i.incident_ref}</span>}
                  <span className="tabular-nums">{i.incident_date ?? "No date"}</span>
                  {i.incident_type && <span>{INCIDENT_TYPE_LABELS[i.incident_type]}</span>}
                  {i.site && <span>{i.site}</span>}
                  {severity && <span>{severity}</span>}
                  {i.is_synthetic && <SyntheticBadge />}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </ListSection>
  );
}
