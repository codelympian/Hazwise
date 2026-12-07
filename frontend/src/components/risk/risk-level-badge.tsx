import { Badge } from "@/components/ui/badge";
import type { RiskLevel } from "@/lib/risk";
import { cn } from "@/lib/utils";

// Colour only where it carries meaning (ADR-020), always beside the word. The level
// text stays in the normal text colour: the yellow "Medium" token is too light for text.
export const LEVEL_SWATCH: Record<RiskLevel, string> = {
  Low: "bg-risk-low",
  Medium: "bg-risk-medium",
  High: "bg-risk-high",
  Critical: "bg-risk-critical",
};

/** Matrix cell tints: light enough for normal text on top in both themes. */
export const LEVEL_TINT: Record<RiskLevel, string> = {
  Low: "bg-risk-low/20",
  Medium: "bg-risk-medium/30",
  High: "bg-risk-high/30",
  Critical: "bg-risk-critical/30",
};

export function RiskLevelBadge({ level, className }: { level: RiskLevel | null; className?: string }) {
  if (level === null) {
    return (
      <Badge variant="outline" className={cn("text-muted-foreground", className)}>
        No level
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className={cn("gap-1.5 font-medium", className)}>
      <span className={cn("size-2 rounded-[2px]", LEVEL_SWATCH[level])} aria-hidden />
      {level}
    </Badge>
  );
}
