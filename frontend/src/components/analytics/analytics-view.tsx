"use client";

import { BarChart3, Info } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useMemo, useRef } from "react";

import { FilterSelect } from "@/components/filter-select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  chartNotes,
  type IncidentAnalytics,
  isDated,
  quarterName,
  queryFrom,
  rangeProblem,
  typeRows,
  useIncidentAnalytics,
} from "@/lib/analytics";
import { useIncidentFilters } from "@/lib/incidents";
import { cn } from "@/lib/utils";

import { ChartCard, CountTable } from "./chart-card";
import { FactorChart, OverTimeChart, SeverityChart, SEVERITY_SERIES, TypeChart } from "./charts";

/** The Analytics page (ADR-066): one filter row, then four charts that all count the same slice. */
export function AnalyticsView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const query = useMemo(() => queryFrom(new URLSearchParams(params.toString())), [params]);
  const problem = rangeProblem(query);
  const filtered = Object.keys(query).length > 0;
  const sites = useIncidentFilters();
  const { data, isPending, isError, isPlaceholderData, refetch } = useIncidentAnalytics(query, !problem);
  const id = useId();

  // Same pattern as the incident table: build the next URL from what we last asked
  // for, because `params` lags behind router.replace().
  const latest = useRef(params.toString());
  useEffect(() => {
    latest.current = params.toString();
  }, [params]);

  function navigate(qs: string) {
    latest.current = qs;
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  function update(changes: Record<string, string | undefined>) {
    const next = new URLSearchParams(latest.current);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    navigate(next.toString());
  }

  const clear = (
    <Button variant="ghost" size="sm" onClick={() => navigate("")}>
      Clear filters
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3" role="group" aria-label="Filters">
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
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `${id}-problem` : undefined}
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
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `${id}-problem` : undefined}
          />
        </div>
        <FilterSelect
          label="Filter by site"
          allLabel="All sites"
          value={query.site_id}
          onChange={(v) => update({ site_id: v })}
          options={(sites.data?.sites ?? []).map((s) => ({ value: s.id, label: `${s.name} (${s.count})` }))}
          className="w-full sm:w-56"
        />
        {filtered && clear}
        <span className="ml-auto text-xs text-muted-foreground tabular-nums" role="status" aria-live="polite">
          {problem ? "" : isPending || isPlaceholderData ? "Loading…" : data ? countText(data.total) : ""}
        </span>
      </div>

      {problem ? (
        <Alert variant="destructive" role="alert" id={`${id}-problem`}>
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      ) : isError ? (
        <div className="flex items-center justify-between gap-3 rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive">
          Couldn&apos;t load the analytics.
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </div>
      ) : isPending ? (
        <div role="status" aria-busy="true" aria-label="Loading charts" className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-72 lg:col-span-2" />
          <Skeleton className="h-72" />
          <Skeleton className="h-72" />
          <Skeleton className="h-72 lg:col-span-2" />
        </div>
      ) : data.total === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-12 text-center">
          <BarChart3 className="size-5 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium">{filtered ? "No incidents match these filters" : "No incidents to chart yet"}</p>
          <p className="max-w-md text-sm text-muted-foreground">
            {filtered
              ? "Try a wider date range or another site."
              : "Upload incident reports, near-miss reports or an incident log. The charts fill in once incidents are extracted."}
          </p>
          {filtered ? (
            clear
          ) : (
            <Button asChild variant="outline" size="sm">
              <Link href="/documents">Go to Documents</Link>
            </Button>
          )}
        </div>
      ) : (
        <Charts data={data} dated={isDated(query)} refreshing={isPlaceholderData} />
      )}
    </div>
  );
}

function countText(n: number): string {
  return `${n} ${n === 1 ? "incident" : "incidents"}`;
}

function NoBars({ children }: { children: string }) {
  return <p className="py-8 text-center text-sm text-muted-foreground">{children}</p>;
}

function Charts({ data, dated, refreshing }: { data: IncidentAnalytics; dated: boolean; refreshing: boolean }) {
  const notes = chartNotes(data, dated);
  return (
    <div className="flex flex-col gap-4">
      {notes.page && (
        <p className="flex items-start gap-2 text-sm text-muted-foreground">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          {notes.page}
        </p>
      )}
      <div
        data-testid="analytics-charts"
        // While new filters load, the old charts stay on screen, dimmed: no flash, no jump.
        aria-busy={refreshing}
        className={cn("grid gap-4 transition-opacity lg:grid-cols-2", refreshing && "opacity-60")}
      >
        <ChartCard
          className="lg:col-span-2"
          title="Incidents per quarter"
          description="Incidents by the quarter they happened in. Quarters with none show as zero."
          synthetic={data.synthetic}
          note={notes.overTime}
          chart={data.over_time.length ? <OverTimeChart data={data} /> : <NoBars>None of these incidents has a date.</NoBars>}
          table={
            <CountTable
              caption="Incidents per quarter"
              columns={["Quarter", "Incidents"]}
              rows={data.over_time.map((q) => ({ key: q.quarter, label: quarterName(q.quarter), counts: [q.count] }))}
            />
          }
        />
        <ChartCard
          title="Incidents by type"
          description="How many incidents of each type."
          synthetic={data.synthetic}
          note={notes.byType}
          chart={<TypeChart data={data} />}
          table={
            <CountTable
              caption="Incidents by type"
              columns={["Type", "Incidents"]}
              rows={typeRows(data).map((t) => ({ key: t.label, label: t.label, counts: [t.count] }))}
            />
          }
        />
        <ChartCard
          title="Actual and potential severity"
          description="Incidents at each severity level: what happened, and what could reasonably have happened. 1 is the lowest."
          synthetic={data.synthetic}
          note={notes.severity}
          chart={<SeverityChart data={data} />}
          table={
            <CountTable
              caption="Incidents at each severity level, actual and potential"
              columns={["Level", ...SEVERITY_SERIES.map((s) => s.name)]}
              rows={data.by_severity.map((s) => ({ key: String(s.level), label: String(s.level), counts: [s.actual, s.potential] }))}
            />
          }
        />
        <ChartCard
          className="lg:col-span-2"
          title="Top contributing factors"
          description="The factors named most often in incident reports."
          synthetic={data.synthetic}
          note={notes.factors}
          chart={
            data.top_factors.length ? <FactorChart data={data} /> : <NoBars>No contributing factors are recorded.</NoBars>
          }
          table={
            <CountTable
              caption="Top contributing factors"
              columns={["Factor", "Incidents"]}
              rows={data.top_factors.map((f) => ({ key: f.factor, label: f.factor, counts: [f.count] }))}
            />
          }
        />
      </div>
    </div>
  );
}
