"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { RiskLevelBadge } from "@/components/risk/risk-level-badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  asLevel,
  type AssessmentListItem,
  type AssessmentQuery,
  type AssessmentStatus,
  STATUS_LABELS,
  useAssessments,
} from "@/lib/assessments";

import { RunBadge, StatusBadge } from "./badges";

const PAGE_SIZE = 20;
const ALL = "all";

/** The filters live in the URL, so "back" from an assessment returns to the same view. */
function queryFrom(params: URLSearchParams): AssessmentQuery {
  const status = params.get("status");
  return {
    status: status && status in STATUS_LABELS ? (status as AssessmentStatus) : undefined,
    mine: params.get("mine") === "true" || undefined,
    offset: Math.max(0, Number(params.get("offset")) || 0),
    limit: PAGE_SIZE,
  };
}

const day = (iso: string | null) => (iso ? iso.slice(0, 10) : "");

export function AssessmentsList() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const query = queryFrom(new URLSearchParams(params.toString()));
  const { data, isPending, isError, refetch, isPlaceholderData } = useAssessments(query);

  function update(changes: Record<string, string | undefined>) {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value === undefined) next.delete(key);
      else next.set(key, value);
    }
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  const total = data?.total ?? 0;
  const page = Math.floor(query.offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section aria-labelledby="history-heading" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="history-heading" className="mr-auto text-base font-semibold">
          Assessment history
        </h2>
        <Select
          value={query.status ?? ALL}
          onValueChange={(v) => update({ status: v === ALL ? undefined : v, offset: undefined })}
        >
          <SelectTrigger size="sm" className="w-40" aria-label="Filter by status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All statuses</SelectItem>
            {Object.entries(STATUS_LABELS).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={query.mine ? "mine" : ALL}
          onValueChange={(v) => update({ mine: v === "mine" ? "true" : undefined, offset: undefined })}
        >
          <SelectTrigger size="sm" className="w-44" aria-label="Filter by author">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Everyone&apos;s</SelectItem>
            <SelectItem value="mine">Created by me</SelectItem>
          </SelectContent>
        </Select>
        <Button size="sm" asChild>
          <Link href="/jobs/new">
            <Plus className="size-3.5" aria-hidden /> New assessment
          </Link>
        </Button>
      </div>
      <p className="text-xs text-muted-foreground tabular-nums" role="status" aria-live="polite">
        {isPending || isPlaceholderData ? "Loading…" : `${total} ${total === 1 ? "assessment" : "assessments"}`}
      </p>

      {isError ? (
        <div className="flex items-center justify-between rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive">
          Couldn&apos;t load assessments.
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </div>
      ) : isPending ? (
        <div role="status" aria-busy="true" aria-label="Loading assessments" className="flex flex-col gap-2">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : (
        <AssessmentsTable items={data.items} filtered={Boolean(query.status || query.mine)} />
      )}

      {pages > 1 && (
        <nav aria-label="Pages" className="flex items-center justify-end gap-2 text-sm">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => update({ offset: page <= 2 ? undefined : String((page - 2) * PAGE_SIZE) })}
          >
            Previous
          </Button>
          <span className="tabular-nums text-muted-foreground">
            Page {page} of {pages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= pages}
            onClick={() => update({ offset: String(page * PAGE_SIZE) })}
          >
            Next
          </Button>
        </nav>
      )}
    </section>
  );
}

export function AssessmentsTable({ items, filtered }: { items: AssessmentListItem[]; filtered: boolean }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Job</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Highest risk</TableHead>
          <TableHead className="text-right">Findings</TableHead>
          <TableHead>Created</TableHead>
          <TableHead>Reviewer</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.length === 0 ? (
          <TableRow>
            <TableCell colSpan={6} className="py-10 text-center whitespace-normal text-muted-foreground">
              {filtered
                ? "No assessments match these filters."
                : "No assessments yet. Start one with New assessment: describe the job, list its activities, and run the analysis."}
            </TableCell>
          </TableRow>
        ) : (
          items.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="whitespace-normal">
                <Link href={`/jobs/${a.id}`} className="font-medium hover:underline">
                  {a.title}
                </Link>
                {a.site && <span className="block text-xs text-muted-foreground">{a.site}</span>}
              </TableCell>
              <TableCell>
                <div className="flex flex-wrap gap-1">
                  <StatusBadge status={a.status} />
                  {a.status === "draft" && a.run_status !== "done" && <RunBadge status={a.run_status} />}
                </div>
              </TableCell>
              <TableCell>
                {a.run_status === "done" || a.status !== "draft" ? (
                  <RiskLevelBadge level={asLevel(a.highest_level)} />
                ) : (
                  <span className="text-xs text-muted-foreground">Not analysed</span>
                )}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {a.finding_count}
                {a.pending_count > 0 && (
                  <span className="block text-xs text-muted-foreground">{a.pending_count} awaiting review</span>
                )}
              </TableCell>
              <TableCell className="text-sm">
                <time dateTime={a.created_at}>{day(a.created_at)}</time>
                {a.created_by && <span className="block text-xs text-muted-foreground">{a.created_by.full_name}</span>}
              </TableCell>
              <TableCell className="text-sm">
                {a.reviewer ? (
                  <>
                    {a.reviewer.full_name}
                    {a.reviewed_at && (
                      <span className="block text-xs text-muted-foreground">
                        signed off <time dateTime={a.reviewed_at}>{day(a.reviewed_at)}</time>
                      </span>
                    )}
                  </>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  );
}
