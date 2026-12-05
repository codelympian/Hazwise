import { Badge } from "@/components/ui/badge";
import { REVIEW_STATUS_LABELS, type ReviewStatus } from "@/lib/incidents";
import { cn } from "@/lib/utils";

type Confidence = "high" | "medium" | "low";

// Colour only where it carries meaning (ADR-020), and always with a word beside it.
const CONFIDENCE: Record<Confidence, { label: string; className: string; title: string }> = {
  high: {
    label: "High",
    className: "border-success/30 text-success",
    title: "The quote was found in the document and states this value",
  },
  medium: {
    label: "Medium",
    className: "border-info/30 text-info",
    title: "The quote was found in the document, but the value was inferred from it",
  },
  low: {
    label: "Low",
    className: "border-warning-foreground/40 text-warning-foreground",
    title: "No quote, or the quote couldn't be found in the document. Check this value",
  },
};

export function ConfidenceBadge({ confidence }: { confidence: Confidence }) {
  const meta = CONFIDENCE[confidence];
  return (
    <Badge variant="outline" className={cn("font-mono text-[10px] uppercase", meta.className)} title={meta.title}>
      {meta.label}
    </Badge>
  );
}

const REVIEW_STYLES: Record<ReviewStatus, string> = {
  unreviewed: "border-border text-muted-foreground",
  verified: "border-success/30 bg-success/10 text-success",
  corrected: "border-info/30 bg-info/10 text-info",
};

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  return (
    <Badge variant="outline" className={cn("font-medium", REVIEW_STYLES[status])}>
      {REVIEW_STATUS_LABELS[status]}
    </Badge>
  );
}

export function CorrectedBadge() {
  return (
    <Badge
      variant="outline"
      className="border-info/30 bg-info/10 font-mono text-[10px] text-info uppercase"
      title="A reviewer changed this value; the extracted value is kept below"
    >
      Corrected
    </Badge>
  );
}
