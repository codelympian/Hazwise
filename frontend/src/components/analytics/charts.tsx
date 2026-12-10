"use client";

// The four Analytics charts (ADR-066), drawn to the dataviz specs: one blue series
// unless two must be compared (actual vs potential, blue and orange, with a legend);
// bars at most 24px with a 4px rounded end; a hairline solid grid; text always in
// text colours, never the series colour. Tooltips add detail but never hold the
// only copy of a number: every value is also in the card's table view.

import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Rectangle,
  Tooltip,
  type TooltipContentProps,
  type TooltipValueType,
  XAxis,
  YAxis,
} from "recharts";

import { type IncidentAnalytics, quarterName, quarterTick, typeRows, wrapLabel } from "@/lib/analytics";

const TICK = { fill: "var(--muted-foreground)", fontSize: 12 };
const VALUE_LABEL = { fill: "var(--foreground)", fontSize: 12 };
const AXIS_LINE = { stroke: "var(--viz-axis)" };
const GRID = "var(--viz-grid)";
const CURSOR = { fill: "var(--muted)", opacity: 0.6 };
const BAR = 24;

type Row = Record<string, string | number>;
type TipProps = Partial<TooltipContentProps<TooltipValueType, string | number>>;

/** Values lead, names follow; each series keyed by a short stroke of its colour. */
function TooltipBox({ active, payload, heading }: TipProps & { heading: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      <p className="mb-1 text-muted-foreground">{heading}</p>
      <ul className="flex flex-col gap-0.5">
        {payload.map((item) => (
          <li key={String(item.dataKey)} className="flex items-center gap-2">
            <span aria-hidden className="h-0.5 w-3 rounded-full" style={{ background: item.color }} />
            <span className="font-semibold tabular-nums">{item.value}</span>
            <span className="text-muted-foreground">{item.name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function headingOf(props: TipProps, key: string): string {
  const row = props.payload?.[0]?.payload as Row | undefined;
  return row ? String(row[key]) : "";
}

// ------------------------------------------------------------------ per quarter

export function OverTimeChart({ data }: { data: IncidentAnalytics }) {
  const rows = data.over_time.map((q) => ({ ...q, name: quarterName(q.quarter) }));
  const first = rows[0]?.name;
  const last = rows.at(-1)?.name;
  return (
    <BarChart
      responsive
      style={{ width: "100%", height: 240 }}
      data={rows}
      margin={{ top: 8, right: 8, bottom: 0, left: -8 }}
      title={`Column chart: incidents per quarter, ${first} to ${last}`}
      desc="Use the arrow keys to read each quarter, or open the Table tab."
    >
      <CartesianGrid vertical={false} stroke={GRID} />
      <XAxis
        dataKey="quarter"
        tickFormatter={quarterTick}
        tick={TICK}
        tickLine={false}
        axisLine={AXIS_LINE}
        interval="preserveStartEnd"
        minTickGap={12}
      />
      <YAxis allowDecimals={false} tick={TICK} tickLine={false} axisLine={false} width={40} />
      <Tooltip cursor={CURSOR} content={(props) => <TooltipBox {...props} heading={headingOf(props, "name")} />} />
      <Bar dataKey="count" name="incidents" fill="var(--viz-1)" maxBarSize={BAR} radius={[4, 4, 0, 0]} />
    </BarChart>
  );
}

// ------------------------------------------------------------------ horizontal bars

function WrappedTick({ x, y, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) {
  const lines = wrapLabel(payload?.value ?? "", 22);
  const top = Number(y) - ((lines.length - 1) * 14) / 2;
  return (
    <text x={Number(x)} y={top} textAnchor="end" dominantBaseline="middle" {...TICK}>
      {lines.map((line, i) => (
        <tspan key={i} x={Number(x)} dy={i === 0 ? 0 : 14}>
          {line}
        </tspan>
      ))}
    </text>
  );
}

type Box = { x?: number | string; y?: number | string; width?: number | string; height?: number | string };

/** The count just past the bar's end. Drawn for a zero too, so "none" never looks like "missing". */
function TipLabel({ x, y, width, height, value }: Box & { value?: unknown }) {
  return (
    <text x={Number(x) + Number(width) + 6} y={Number(y) + Number(height) / 2} dominantBaseline="middle" {...VALUE_LABEL}>
      {String(value)}
    </text>
  );
}

/** Horizontal bars, each labelled with its count at the tip, so no value axis. */
function HorizontalBars({
  rows,
  rowHeight,
  labelWidth,
  wrap,
  title,
}: {
  rows: { label: string; count: number }[];
  rowHeight: number;
  labelWidth: number;
  wrap?: boolean;
  title: string;
}) {
  return (
    <BarChart
      responsive
      layout="vertical"
      style={{ width: "100%", height: rows.length * rowHeight + 8 }}
      data={rows}
      margin={{ top: 4, right: 32, bottom: 4, left: 0 }}
      title={title}
      desc="Use the arrow keys to read each bar, or open the Table tab."
    >
      <XAxis type="number" hide allowDecimals={false} />
      <YAxis
        type="category"
        dataKey="label"
        width={labelWidth}
        tick={wrap ? <WrappedTick /> : TICK}
        tickLine={false}
        axisLine={AXIS_LINE}
        interval={0}
      />
      <Tooltip cursor={CURSOR} content={(props) => <TooltipBox {...props} heading={headingOf(props, "label")} />} />
      {/* A custom shape keeps zero bars in the layout (Recharts drops them otherwise),
          so a zero still gets its "0" label; the rectangle itself draws nothing at width 0. */}
      <Bar
        dataKey="count"
        name="incidents"
        fill="var(--viz-1)"
        maxBarSize={20}
        radius={[0, 4, 4, 0]}
        shape={(props: React.ComponentProps<typeof Rectangle>) => <Rectangle {...props} />}
      >
        <LabelList dataKey="count" content={<TipLabel />} />
      </Bar>
    </BarChart>
  );
}

export function TypeChart({ data }: { data: IncidentAnalytics }) {
  return (
    <HorizontalBars rows={typeRows(data)} rowHeight={32} labelWidth={112} title="Bar chart: incidents by type" />
  );
}

export function FactorChart({ data }: { data: IncidentAnalytics }) {
  const rows = data.top_factors.map((f) => ({ label: f.factor, count: f.count }));
  return (
    <HorizontalBars
      rows={rows}
      rowHeight={40}
      labelWidth={156}
      wrap
      title="Bar chart: the most named contributing factors"
    />
  );
}

// ------------------------------------------------------------------ severity

export const SEVERITY_SERIES = [
  { key: "actual", name: "Actual", colour: "var(--viz-1)", swatch: "bg-viz-1" },
  { key: "potential", name: "Potential", colour: "var(--viz-2)", swatch: "bg-viz-2" },
] as const;

export function SeverityChart({ data }: { data: IncidentAnalytics }) {
  const rows = data.by_severity.map((s) => ({ ...s, name: `Level ${s.level}` }));
  return (
    <div className="flex flex-col gap-2">
      {/* Two series, so a legend: the swatch carries the colour, the text stays in text colour. */}
      <ul className="flex gap-4 text-xs text-muted-foreground" aria-label="Legend">
        {SEVERITY_SERIES.map((s) => (
          <li key={s.key} className="flex items-center gap-1.5">
            <span aria-hidden className={`size-2.5 rounded-sm ${s.swatch}`} />
            {s.name}
          </li>
        ))}
      </ul>
      <BarChart
        responsive
        style={{ width: "100%", height: 240 }}
        data={rows}
        margin={{ top: 8, right: 8, bottom: 16, left: -8 }}
        title="Grouped column chart: incidents at each severity level, actual and potential"
        desc="Use the arrow keys to read each level, or open the Table tab."
        barGap={4}
      >
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis
          dataKey="level"
          tick={TICK}
          tickLine={false}
          axisLine={AXIS_LINE}
          interval={0}
          label={{ value: "Severity level", position: "insideBottom", offset: -12, ...TICK }}
        />
        <YAxis allowDecimals={false} tick={TICK} tickLine={false} axisLine={false} width={40} />
        <Tooltip cursor={CURSOR} content={(props) => <TooltipBox {...props} heading={headingOf(props, "name")} />} />
        {SEVERITY_SERIES.map((s) => (
          <Bar key={s.key} dataKey={s.key} name={s.name} fill={s.colour} maxBarSize={BAR} radius={[4, 4, 0, 0]} />
        ))}
      </BarChart>
    </div>
  );
}
