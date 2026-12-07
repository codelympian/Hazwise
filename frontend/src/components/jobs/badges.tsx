import { Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  type AssessmentStatus,
  type EvidenceStrength,
  type FindingReview,
  type FindingSource,
  REVIEW_LABELS,
  RUN_LABELS,
  type RunStatus,
  SOURCE_LABELS,
  STATUS_LABELS,
  STRENGTH_LABELS,
} from "@/lib/assessments";
import { cn } from "@/lib/utils";

/** Shared field styling for textareas (the Input component covers single lines). */
export const CONTROL =
  "w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm dark:bg-input/30";
export const CHECK = "size-4 shrink-0 accent-primary disabled:opacity-50";

// Colour only where it carries meaning (ADR-020), always with the word.
const STATUS_STYLES: Record<AssessmentStatus, string> = {
  draft: "text-muted-foreground",
  in_review: "border-info/30 bg-info/10 text-info",
  reviewed: "border-success/30 bg-success/10 text-success",
};

export function StatusBadge({ status }: { status: AssessmentStatus }) {
  return (
    <Badge variant="outline" className={cn("font-medium", STATUS_STYLES[status])}>
      {STATUS_LABELS[status]}
    </Badge>
  );
}

const RUN_STYLES: Record<RunStatus, string> = {
  idle: "text-muted-foreground",
  queued: "text-info border-info/30",
  running: "text-info border-info/30",
  done: "text-muted-foreground",
  failed: "border-destructive/40 text-destructive",
};

export function RunBadge({ status }: { status: RunStatus }) {
  return (
    <Badge variant="outline" className={RUN_STYLES[status]}>
      {RUN_LABELS[status]}
    </Badge>
  );
}

export function SourceBadge({ source }: { source: FindingSource }) {
  if (source === "ai_suggested") {
    return (
      <Badge variant="outline" className="gap-1 border-info/30 bg-info/10 font-medium text-info">
        <Sparkles className="size-3" aria-hidden />
        {SOURCE_LABELS[source]}
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="text-muted-foreground">
      {SOURCE_LABELS[source]}
    </Badge>
  );
}

const REVIEW_STYLES: Record<FindingReview, string> = {
  pending: "text-muted-foreground",
  accepted: "border-success/30 bg-success/10 text-success",
  edited: "border-info/30 bg-info/10 text-info",
  rejected: "border-destructive/40 text-destructive",
};

export function FindingReviewBadge({ status }: { status: FindingReview }) {
  return (
    <Badge variant="outline" className={cn("font-medium", REVIEW_STYLES[status])}>
      {REVIEW_LABELS[status]}
    </Badge>
  );
}

const STRENGTH_STYLES: Record<EvidenceStrength, string> = {
  strong: "text-foreground",
  some: "text-foreground",
  none: "border-warning-foreground/40 text-warning-foreground",
};

export function StrengthBadge({ strength }: { strength: EvidenceStrength }) {
  return (
    <Badge variant="outline" className={STRENGTH_STYLES[strength]}>
      {STRENGTH_LABELS[strength]}
    </Badge>
  );
}
