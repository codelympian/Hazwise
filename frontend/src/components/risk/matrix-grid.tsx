import { HScroll } from "@/components/h-scroll";
import type { PreviewCell } from "@/lib/risk";
import { SCALE } from "@/lib/risk";
import { cn } from "@/lib/utils";

import { LEVEL_TINT } from "./risk-level-badge";

type Level = { level: number; label: string };

/**
 * The 5x5 matrix as a real table: severity rows (5 at the top, as risk matrices are
 * usually drawn) and likelihood columns, so a screen reader announces both headers
 * with each cell. Every cell states its score and level in words.
 */
export function MatrixGrid({
  caption,
  severity,
  likelihood,
  cells,
}: {
  caption: string;
  severity: Level[];
  likelihood: Level[];
  cells: PreviewCell[];
}) {
  const label = (levels: Level[], n: number) => levels.find((item) => item.level === n)?.label ?? "";
  const cellAt = (s: number, l: number) => cells.find((c) => c.severity === s && c.likelihood === l);

  return (
    <HScroll label="Risk matrix">
      <table className="w-full min-w-[34rem] border-separate border-spacing-1 text-sm">
        <caption className="mb-2 text-left text-sm text-muted-foreground">{caption}</caption>
        <thead>
          <tr>
            <td className="p-1 text-xs text-muted-foreground">
              <span className="sr-only">Severity by likelihood</span>
              <span aria-hidden>Severity ↓ · Likelihood →</span>
            </td>
            {SCALE.map((l) => (
              <th key={l} scope="col" className="p-1 text-left align-bottom text-xs font-medium">
                <span className="font-mono">{l}</span> {label(likelihood, l)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...SCALE].reverse().map((s) => (
            <tr key={s}>
              <th scope="row" className="w-36 p-1 text-left text-xs font-medium">
                <span className="font-mono">{s}</span> {label(severity, s)}
              </th>
              {SCALE.map((l) => {
                const cell = cellAt(s, l);
                const levels = cell?.levels ?? [];
                const problem = levels.length !== 1;
                return (
                  <td
                    key={l}
                    className={cn(
                      "h-14 rounded-md px-2 py-1 align-top",
                      problem ? "border-2 border-dashed border-destructive" : LEVEL_TINT[levels[0]],
                    )}
                  >
                    <span className="block font-mono text-xs text-foreground/80">{cell?.score ?? s * l}</span>
                    <span className={cn("block font-medium", problem && "text-destructive")}>
                      {levels.length === 0 ? "No band" : levels.join(" and ")}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </HScroll>
  );
}
