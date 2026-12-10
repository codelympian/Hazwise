"use client";

import { type ReactNode, useId } from "react";

import { SyntheticBadge } from "@/components/documents/badges";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

/**
 * One chart with its table view (ADR-066): the table holds every number the chart
 * shows, so nothing depends on hovering. The note says what the chart leaves out.
 */
export function ChartCard({
  title,
  description,
  synthetic,
  note,
  chart,
  table,
  className,
}: {
  title: string;
  description: string;
  synthetic: boolean;
  note?: string | null;
  chart: ReactNode;
  table: ReactNode;
  className?: string;
}) {
  const id = useId();
  return (
    <section aria-labelledby={`${id}-title`} className={cn("flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4", className)}>
      <Tabs defaultValue="chart" className="gap-3">
        <div className="flex flex-wrap items-start justify-between gap-x-2 gap-y-1">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            <h2 id={`${id}-title`} className="text-sm font-semibold">
              {title}
            </h2>
            {synthetic && <SyntheticBadge label="SYNTHETIC DATA" title="Counted from fictional demo incidents" />}
          </div>
          <TabsList aria-label={`Show ${title.toLowerCase()} as`}>
            <TabsTrigger value="chart" className="px-2.5">
              Chart
            </TabsTrigger>
            <TabsTrigger value="table" className="px-2.5">
              Table
            </TabsTrigger>
          </TabsList>
          <p className="basis-full text-xs text-muted-foreground">{description}</p>
        </div>
        <TabsContent value="chart">{chart}</TabsContent>
        <TabsContent value="table">{table}</TabsContent>
      </Tabs>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </section>
  );
}

/** The table view: a label column and one or more count columns. */
export function CountTable({
  caption,
  columns,
  rows,
}: {
  caption: string;
  columns: [string, ...string[]];
  rows: { key: string; label: string; counts: number[] }[];
}) {
  return (
    // No height cap: a scrolling box would need its own Tab stop (axe: scrollable-region-focusable),
    // and these tables are short (12 quarters, 10 factors at most in practice).
    <div className="rounded-md border">
      <Table>
        <caption className="sr-only">{caption}</caption>
        <TableHeader>
          <TableRow>
            {columns.map((column, i) => (
              <TableHead key={column} className={i > 0 ? "text-right" : undefined}>
                {column}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.key}>
              <TableCell className="whitespace-normal">{row.label}</TableCell>
              {row.counts.map((count, i) => (
                <TableCell key={columns[i + 1]} className="text-right tabular-nums">
                  {count}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
