import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

import { TableHead } from "@/components/ui/table";
import type { IncidentSort, SortOrder } from "@/lib/incidents";
import { cn } from "@/lib/utils";

/**
 * A column header that sorts the table. The header carries `aria-sort` and the
 * control inside is a real button, so keyboard and screen reader users get both
 * the current state and a way to change it.
 */
export function SortableHead({
  label,
  hint,
  column,
  sort,
  order,
  onSort,
  className,
}: {
  label: string;
  /** A smaller second line, kept inside the button so it's part of the name. */
  hint?: string;
  column: IncidentSort;
  sort: IncidentSort;
  order: SortOrder;
  onSort: (column: IncidentSort, order: SortOrder) => void;
  className?: string;
}) {
  const active = sort === column;
  const Icon = !active ? ArrowUpDown : order === "asc" ? ArrowUp : ArrowDown;
  // A new column starts descending (newest, most severe first); the active one flips.
  const next: SortOrder = active && order === "desc" ? "asc" : "desc";
  return (
    <TableHead aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"} className={className}>
      <button
        type="button"
        onClick={() => onSort(column, next)}
        className={cn(
          "-mx-1 inline-flex items-center gap-1 rounded px-1 py-0.5 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
          active ? "text-foreground" : "text-muted-foreground",
        )}
      >
        {hint ? (
          <span className="flex flex-col items-start leading-tight">
            <span>{label}</span>
            {/* The space keeps the name "Severity actual / potential", not one word. */}{" "}
            <span className="text-[11px] font-normal text-muted-foreground">{hint}</span>
          </span>
        ) : (
          label
        )}
        <Icon className="size-3.5" aria-hidden />
      </button>
    </TableHead>
  );
}
