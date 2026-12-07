"use client";

import Link from "next/link";

import { Skeleton } from "@/components/ui/skeleton";
import { INCIDENT_TYPE_LABELS, type SimilarIncidents, useSimilarIncidents } from "@/lib/incidents";

/** Matches and the counted patterns across them. Every reason is computed from data. */
export function SimilarList({ data }: { data: SimilarIncidents }) {
  if (data.matches.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No similar incidents found. Nothing else shares enough of the activity, hazard, equipment, factors or
        description.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      {data.statements.length > 0 && (
        <ul className="flex flex-col gap-1 rounded-md bg-muted/50 p-3 text-sm" aria-label="Patterns across the matches">
          {data.statements.map((statement) => (
            <li key={statement}>{statement}</li>
          ))}
        </ul>
      )}
      <ol className="flex flex-col gap-3">
        {data.matches.map((match) => (
          <li key={match.id} className="rounded-md border p-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <Link href={`/incidents/${match.id}`} className="text-sm font-medium hover:underline">
                {match.incident_ref ? `${match.incident_ref} · ` : ""}
                {match.title}
              </Link>
              <span className="text-xs text-muted-foreground tabular-nums">{Math.round(match.score * 100)}% match</span>
            </div>
            <p className="mt-0.5 text-xs text-muted-foreground">
              {[match.incident_date, match.site, match.incident_type && INCIDENT_TYPE_LABELS[match.incident_type]]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Why it matched">
              {match.reasons.map((reason) => (
                <li key={reason} className="rounded border px-1.5 py-0.5 text-xs">
                  {reason}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function SimilarIncidents({ id }: { id: string }) {
  const { data, isPending, isError, refetch } = useSimilarIncidents(id);
  if (isPending) return <Skeleton role="status" className="h-32 w-full" aria-busy="true" aria-label="Loading similar incidents" />;
  if (isError) {
    return (
      <p className="text-sm text-destructive">
        Couldn&apos;t load similar incidents.{" "}
        <button type="button" className="underline" onClick={() => void refetch()}>
          Retry
        </button>
      </p>
    );
  }
  return <SimilarList data={data} />;
}
