"use client";

import { Flag, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { SyntheticBadge } from "@/components/documents/badges";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  INCIDENT_TYPE_LABELS,
  type IncidentQuery,
  type IncidentSort,
  type IncidentType,
  REVIEW_STATUS_LABELS,
  type ReviewStatus,
  type SortOrder,
  useIncidentFilters,
  useIncidents,
} from "@/lib/incidents";

import { ReviewStatusBadge } from "./badges";
import { SortableHead } from "./sortable-head";

const PAGE_SIZE = 25;
const ALL = "all";
const FLAGGED = "flagged";
const SORTS: IncidentSort[] = ["incident_date", "actual_severity", "potential_severity", "incident_ref", "site", "updated_at"];
const TEXT_PARAMS = ["q", "site_id", "hazard_category", "activity", "equipment", "date_from", "date_to"] as const;

/** The table's state lives in the URL, so "back" from an incident returns to the same view. */
function queryFrom(params: URLSearchParams): IncidentQuery {
  const query: IncidentQuery = { offset: Number(params.get("offset")) || 0, limit: PAGE_SIZE };
  for (const name of TEXT_PARAMS) {
    const value = params.get(name);
    if (value) query[name] = value;
  }
  const type = params.get("incident_type");
  if (type && type in INCIDENT_TYPE_LABELS) query.incident_type = type as IncidentType;
  const review = params.get("review_status");
  if (review && review in REVIEW_STATUS_LABELS) query.review_status = review as ReviewStatus;
  if (params.get("flagged") === "true") query.flagged = true;
  const severity = Number(params.get("min_potential_severity"));
  if (severity >= 1 && severity <= 5) query.min_potential_severity = severity;
  const sort = params.get("sort");
  if (sort && (SORTS as string[]).includes(sort)) query.sort = sort as IncidentSort;
  if (params.get("order") === "asc") query.order = "asc";
  return query;
}

function FilterSelect({
  label,
  value,
  onChange,
  allLabel,
  options,
  className,
}: {
  label: string;
  value: string | undefined;
  onChange: (value: string | undefined) => void;
  allLabel: string;
  options: { value: string; label: string }[];
  className?: string;
}) {
  return (
    <Select value={value ?? ALL} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
      <SelectTrigger size="sm" className={className ?? "w-44"} aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{allLabel}</SelectItem>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function IncidentsTable() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const query = useMemo(() => queryFrom(new URLSearchParams(params.toString())), [params]);
  const [search, setSearch] = useState(query.q ?? "");
  const [equipment, setEquipment] = useState(query.equipment ?? "");
  const options = useIncidentFilters();
  const id = useId();

  // The query we last asked for. A navigation is a transition, so `params` lags
  // behind router.replace(); building the next URL from `params` would bring back
  // filters that were just cleared. Every change starts from this instead.
  const latest = useRef(params.toString());
  useEffect(() => {
    latest.current = params.toString();
  }, [params]);

  function navigate(qs: string) {
    latest.current = qs;
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  function update(changes: Record<string, string | undefined>, keepPage = false) {
    const next = new URLSearchParams(latest.current);
    for (const [key, value] of Object.entries(changes)) {
      if (value === undefined || value === "") next.delete(key);
      else next.set(key, value);
    }
    if (!keepPage) next.delete("offset");
    navigate(next.toString());
  }

  // Debounce the free-text boxes so typing doesn't fire a request per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => {
      const current = new URLSearchParams(latest.current);
      if ((current.get("q") ?? "") !== search.trim() || (current.get("equipment") ?? "") !== equipment.trim()) {
        update({ q: search.trim() || undefined, equipment: equipment.trim() || undefined });
      }
    }, 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only the typed text should trigger this
  }, [search, equipment]);

  const { data, isPending, isError, refetch, isPlaceholderData } = useIncidents(query);
  const total = data?.total ?? 0;
  const page = Math.floor(query.offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const sort = query.sort ?? "incident_date";
  const order = query.order ?? "desc";
  const filtered = [...params.keys()].some((k) => !["sort", "order", "offset"].includes(k));
  const onSort = (column: IncidentSort, nextOrder: SortOrder) => update({ sort: column, order: nextOrder });

  return (
    <section aria-label="Incidents" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <Input
          placeholder="Search ID, title or summary"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="h-8 w-full sm:w-64"
          aria-label="Search incidents"
          type="search"
        />
        <FilterSelect
          label="Filter by type"
          allLabel="All types"
          value={query.incident_type ?? undefined}
          onChange={(v) => update({ incident_type: v })}
          options={Object.entries(INCIDENT_TYPE_LABELS).map(([value, label]) => ({ value, label }))}
          className="w-36"
        />
        <FilterSelect
          label="Filter by site"
          allLabel="All sites"
          value={query.site_id ?? undefined}
          onChange={(v) => update({ site_id: v })}
          options={(options.data?.sites ?? []).map((s) => ({ value: s.id, label: `${s.name} (${s.count})` }))}
          className="w-56"
        />
        <FilterSelect
          label="Filter by hazard category"
          allLabel="All categories"
          value={query.hazard_category ?? undefined}
          onChange={(v) => update({ hazard_category: v })}
          options={(options.data?.hazard_categories ?? []).map((c) => ({ value: c.value, label: `${c.value} (${c.count})` }))}
          className="w-52"
        />
        <FilterSelect
          label="Filter by potential severity"
          allLabel="Any potential severity"
          value={query.min_potential_severity ? String(query.min_potential_severity) : undefined}
          onChange={(v) => update({ min_potential_severity: v })}
          options={[2, 3, 4, 5].map((n) => ({ value: String(n), label: n === 5 ? "Potential 5" : `Potential ${n} or more` }))}
          className="w-48"
        />
        <FilterSelect
          label="Filter by review status"
          allLabel="Any review status"
          value={query.flagged ? FLAGGED : (query.review_status ?? undefined)}
          onChange={(v) =>
            update(v === FLAGGED ? { flagged: "true", review_status: undefined } : { review_status: v, flagged: undefined })
          }
          options={[
            { value: FLAGGED, label: "Needs attention (flagged)" },
            ...Object.entries(REVIEW_STATUS_LABELS).map(([value, label]) => ({ value, label })),
          ]}
          className="w-52"
        />
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <FilterSelect
          label="Filter by activity"
          allLabel="All activities"
          value={query.activity ?? undefined}
          onChange={(v) => update({ activity: v })}
          options={(options.data?.activities ?? []).map((a) => ({ value: a.value, label: `${a.value} (${a.count})` }))}
          className="w-64"
        />
        <Input
          placeholder="Equipment contains…"
          value={equipment}
          onChange={(e) => setEquipment(e.target.value)}
          className="h-8 w-48"
          aria-label="Filter by equipment"
        />
        <div className="flex flex-wrap items-center gap-1.5">
          <Label htmlFor={`${id}-from`} className="text-xs font-normal text-muted-foreground">
            From
          </Label>
          <Input
            id={`${id}-from`}
            type="date"
            className="h-8 w-40"
            value={query.date_from ?? ""}
            onChange={(e) => update({ date_from: e.target.value })}
          />
          <Label htmlFor={`${id}-to`} className="text-xs font-normal text-muted-foreground">
            to
          </Label>
          <Input
            id={`${id}-to`}
            type="date"
            className="h-8 w-40"
            value={query.date_to ?? ""}
            onChange={(e) => update({ date_to: e.target.value })}
          />
        </div>
        {filtered && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setSearch("");
              setEquipment("");
              navigate("");
            }}
          >
            Clear filters
          </Button>
        )}
        <span className="ml-auto text-xs text-muted-foreground tabular-nums" role="status" aria-live="polite">
          {isPending || isPlaceholderData ? "Loading…" : `${total} ${total === 1 ? "incident" : "incidents"}`}
        </span>
      </div>

      {isError ? (
        <div className="flex items-center justify-between rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive">
          Couldn&apos;t load incidents.
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </div>
      ) : isPending ? (
        <div role="status" className="flex flex-col gap-2" aria-busy="true" aria-label="Loading incidents">
          {Array.from({ length: 8 }, (_, i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      ) : data.items.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-12 text-center">
          <TriangleAlert className="size-5 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium">{filtered ? "No incidents match these filters" : "No incidents extracted yet"}</p>
          <p className="max-w-md text-sm text-muted-foreground">
            {filtered
              ? "Try a different search or clear the filters."
              : "Upload incident reports, near-miss reports or an incident log on the Documents page. Incidents are extracted automatically once a document is processed."}
          </p>
        </div>
      ) : (
        <div
          className={`overflow-x-auto rounded-md border transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}
          // While a new filter or sort loads, the previous rows stay on screen (dimmed).
          aria-busy={isPlaceholderData}
        >
          <Table>
            <TableHeader>
              <TableRow>
                <SortableHead label="Incident" column="incident_ref" sort={sort} order={order} onSort={onSort} />
                <SortableHead label="Date" column="incident_date" sort={sort} order={order} onSort={onSort} />
                <SortableHead label="Site" column="site" sort={sort} order={order} onSort={onSort} className="hidden lg:table-cell" />
                <TableHead className="hidden md:table-cell">Hazard category</TableHead>
                <SortableHead
                  label="Severity"
                  hint="actual / potential"
                  column="potential_severity"
                  sort={sort}
                  order={order}
                  onSort={onSort}
                  className="hidden sm:table-cell"
                />
                <TableHead>Review</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((incident) => (
                <TableRow key={incident.id}>
                  <TableCell className="max-w-[24rem] whitespace-normal">
                    <Link href={`/incidents/${incident.id}`} className="font-medium hover:underline">
                      <span className="line-clamp-1">{incident.title}</span>
                    </Link>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground">
                      {incident.incident_ref && <span className="shrink-0 font-mono">{incident.incident_ref}</span>}
                      {incident.incident_type && <span className="shrink-0">· {INCIDENT_TYPE_LABELS[incident.incident_type]}</span>}
                      {incident.summary && <span className="hidden truncate xl:inline">· {incident.summary}</span>}
                      {incident.is_synthetic && <SyntheticBadge />}
                    </div>
                  </TableCell>
                  <TableCell className="text-sm tabular-nums">{incident.incident_date ?? "—"}</TableCell>
                  <TableCell className="hidden max-w-[14rem] truncate text-sm lg:table-cell">{incident.site ?? "—"}</TableCell>
                  <TableCell className="hidden max-w-[12rem] truncate text-sm md:table-cell">{incident.hazard_category ?? "—"}</TableCell>
                  <TableCell className="hidden text-sm tabular-nums sm:table-cell">
                    {incident.actual_severity ?? "—"} / {incident.potential_severity ?? "—"}
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <ReviewStatusBadge status={incident.review_status} />
                      {incident.flag_count > 0 && (
                        <span className="inline-flex items-center gap-1 text-xs text-warning-foreground">
                          <Flag className="size-3" aria-hidden />
                          {incident.flag_count} {incident.flag_count === 1 ? "flag" : "flags"}
                        </span>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {pages > 1 && (
        <nav aria-label="Pages" className="flex items-center justify-end gap-2 text-sm">
          <span className="text-muted-foreground tabular-nums">
            Page {page} of {pages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => update({ offset: String(query.offset - PAGE_SIZE) }, true)}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= pages}
            onClick={() => update({ offset: String(query.offset + PAGE_SIZE) }, true)}
          >
            Next
          </Button>
        </nav>
      )}
    </section>
  );
}
