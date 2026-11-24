import type { MetadataField } from "@/lib/documents";

import { ProvenanceBadge } from "./badges";

const FIELD_LABELS: Record<string, string> = {
  title: "Title",
  document_type: "Document type",
  incident_date: "Incident date",
  report_date: "Report date",
  site: "Site",
  department: "Department",
  activity: "Activity",
  equipment: "Equipment",
  category: "Category",
  severity: "Severity",
  keywords: "Keywords",
  filename: "Filename",
};

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.join(", ");
  return String(value);
}

export function MetadataTable({ metadata }: { metadata: Record<string, MetadataField> }) {
  const names = Object.keys(FIELD_LABELS).filter((name) => name in metadata);
  return (
    <dl className="divide-y text-sm">
      {names.map((name) => {
        const field = metadata[name];
        return (
          <div key={name} className="grid grid-cols-[7.5rem_1fr] gap-3 py-2">
            <dt className="text-muted-foreground">{FIELD_LABELS[name]}</dt>
            <dd className="flex min-w-0 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="break-words">{display(field.value)}</span>
                <ProvenanceBadge provenance={field.provenance} />
              </div>
              {field.conflict && (
                <span className="text-xs text-warning-foreground">
                  Conflicting values in the document: {field.conflict.join(" vs ")}. Needs human review.
                </span>
              )}
              {field.note && !field.conflict && <span className="text-xs text-muted-foreground">{field.note}</span>}
              {field.evidence && field.provenance === "extracted" && (
                <span className="truncate font-mono text-[11px] text-muted-foreground" title={field.evidence}>
                  “{field.evidence}”
                </span>
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
