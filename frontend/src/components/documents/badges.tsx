import { Badge } from "@/components/ui/badge";
import type { DocumentStatus, MetadataField } from "@/lib/documents";
import { STATUS_LABELS } from "@/lib/documents";
import { cn } from "@/lib/utils";

// Colour only where it carries meaning (ADR-020): status and provenance.
const STATUS_STYLES: Record<DocumentStatus, string> = {
  uploaded: "border-info/30 bg-info/10 text-info",
  processing: "border-info/30 bg-info/10 text-info",
  ready: "border-success/30 bg-success/10 text-success",
  failed: "border-destructive/30 bg-destructive/10 text-destructive",
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  return (
    <Badge variant="outline" className={cn("gap-1.5 font-medium", STATUS_STYLES[status])}>
      {(status === "uploaded" || status === "processing") && (
        <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden />
      )}
      {STATUS_LABELS[status]}
    </Badge>
  );
}

const PROVENANCE: Record<MetadataField["provenance"], { label: string; className: string; title: string }> = {
  extracted: {
    label: "From document",
    className: "border-success/30 text-success",
    title: "Found verbatim in the document",
  },
  inferred: {
    label: "Inferred",
    className: "border-info/30 text-info",
    title: "A rule-based guess, not stated in the document",
  },
  unavailable: {
    label: "Not found in document",
    className: "border-border text-muted-foreground",
    title: "Not found in the document. Never filled in by guessing",
  },
};

export function ProvenanceBadge({ provenance }: { provenance: MetadataField["provenance"] }) {
  const meta = PROVENANCE[provenance];
  return (
    // Plain words, in sentence case (ADR-090).
    <Badge variant="outline" className={cn("text-[11px] font-normal", meta.className)} title={meta.title}>
      {meta.label}
    </Badge>
  );
}

export function SyntheticBadge({
  label = "SYNTHETIC",
  title = "Fictional demo data, not a real event",
}: {
  label?: string;
  title?: string;
}) {
  return (
    <Badge
      variant="outline"
      className="border-warning-foreground/30 bg-warning font-mono text-[10px] text-warning-foreground"
      title={title}
    >
      {label}
    </Badge>
  );
}
