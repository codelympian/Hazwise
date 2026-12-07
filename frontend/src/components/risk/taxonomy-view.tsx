"use client";

import { useId, useState } from "react";

import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Taxonomy } from "@/lib/risk";

type Named = { code: string; name: string; synonyms?: string[] };

function matches(item: Named, term: string): boolean {
  if (!term) return true;
  return [item.name, item.code, ...(item.synonyms ?? [])].some((text) => text.toLowerCase().includes(term));
}

function count(shown: number, total: number): string {
  return shown === total ? `${total}` : `${shown} of ${total}`;
}

/**
 * The org's activities, hazards and safeguard checks. Read-only: they change in the
 * seed files, because incident codes and rules depend on them (ADR-050).
 */
export function TaxonomyView({ taxonomy }: { taxonomy: Taxonomy }) {
  const [filter, setFilter] = useState("");
  const id = useId();
  const term = filter.trim().toLowerCase();
  const activities = taxonomy.activities.filter((item) => matches(item, term));
  const hazards = taxonomy.hazards.filter((item) => matches(item, term));
  const controls = taxonomy.controls.filter((item) => matches(item, term));

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-filter`} className="text-sm font-medium">
          Filter the taxonomy
        </label>
        <Input
          id={`${id}-filter`}
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Name, code or synonym, e.g. welding"
          className="max-w-sm"
          aria-describedby={`${id}-note`}
        />
        <p id={`${id}-note`} className="text-xs text-muted-foreground">
          Synonyms are the words that link incidents to these codes. The taxonomy is changed in the seed files, not here.
        </p>
      </div>

      <section aria-labelledby={`${id}-activities`} className="flex flex-col gap-3">
        <h2 id={`${id}-activities`} className="text-base font-semibold">
          Activities ({count(activities.length, taxonomy.activities.length)})
        </h2>
        {activities.length === 0 ? (
          <p className="text-sm text-muted-foreground">No activity matches.</p>
        ) : (
          <ul className="divide-y rounded-lg border">
            {activities.map((activity) => (
              <li key={activity.code} className="flex flex-col gap-2 p-4 text-sm">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <h3 className="font-medium">{activity.name}</h3>
                  <span className="font-mono text-xs text-muted-foreground">{activity.code}</span>
                </div>
                <p className="text-muted-foreground">{activity.description}</p>
                {activity.synonyms.length > 0 && (
                  <p className="text-xs">
                    <span className="text-muted-foreground">Also matched by:</span> {activity.synonyms.join(", ")}
                  </p>
                )}
                {activity.hazards.length > 0 && (
                  <div>
                    <p className="text-xs text-muted-foreground">Can cause:</p>
                    <dl className="mt-1 grid gap-x-3 gap-y-1 sm:grid-cols-[12rem_minmax(0,1fr)]">
                      {activity.hazards.map((hazard) => (
                        <div key={hazard.code} className="contents">
                          <dt className="font-medium">{hazard.name}</dt>
                          <dd className="text-muted-foreground">{hazard.rationale}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby={`${id}-hazards`} className="flex flex-col gap-3">
        <h2 id={`${id}-hazards`} className="text-base font-semibold">
          Hazards ({count(hazards.length, taxonomy.hazards.length)})
        </h2>
        <NamedTable items={hazards} empty="No hazard matches." showSynonyms />
      </section>

      <section aria-labelledby={`${id}-controls`} className="flex flex-col gap-3">
        <h2 id={`${id}-controls`} className="text-base font-semibold">
          Safeguard checks ({count(controls.length, taxonomy.controls.length)})
        </h2>
        <p className="text-sm text-muted-foreground">
          Checks a job can confirm. A rule can fire when one isn&apos;t confirmed.
        </p>
        <NamedTable items={controls} empty="No safeguard check matches." />
      </section>
    </div>
  );
}

function NamedTable({
  items,
  empty,
  showSynonyms = false,
}: {
  items: (Named & { description: string })[];
  empty: string;
  showSynonyms?: boolean;
}) {
  if (items.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Name</TableHead>
          <TableHead>Description</TableHead>
          {showSynonyms && <TableHead>Also matched by</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.code}>
            <TableCell className="align-top whitespace-normal">
              <span className="font-medium">{item.name}</span>
              <span className="block font-mono text-xs text-muted-foreground">{item.code}</span>
            </TableCell>
            <TableCell className="align-top whitespace-normal text-muted-foreground">{item.description}</TableCell>
            {showSynonyms && (
              <TableCell className="align-top whitespace-normal">{item.synonyms?.join(", ") || "None"}</TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
