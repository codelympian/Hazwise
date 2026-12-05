import Link from "next/link";

import { viewerHref } from "@/lib/assistant";
import {
  evidenceLocation,
  FIELD_GROUPS,
  FIELD_LABELS,
  type FieldEvidence,
  INCIDENT_TYPE_LABELS,
  type IncidentDetail,
  type IncidentType,
  LIST_FIELDS,
  SEVERITY_FIELDS,
} from "@/lib/incidents";

import { ConfidenceBadge, CorrectedBadge } from "./badges";

const isList = (field: string) => (LIST_FIELDS as readonly string[]).includes(field);
const isSeverity = (field: string) => (SEVERITY_FIELDS as readonly string[]).includes(field);

function NotStated() {
  return <span className="text-muted-foreground">Not stated</span>;
}

function Value({ field, value }: { field: string; value: unknown }) {
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && value.length === 0)) {
    return <NotStated />;
  }
  if (Array.isArray(value)) {
    return (
      <ul className="flex list-disc flex-col gap-0.5 pl-4">
        {value.map((item, i) => (
          <li key={i}>{String(item)}</li>
        ))}
      </ul>
    );
  }
  if (field === "incident_type") return <>{INCIDENT_TYPE_LABELS[value as IncidentType] ?? String(value)}</>;
  if (isSeverity(field)) {
    return (
      <>
        <span>{String(value)}</span>
        <span className="text-muted-foreground"> of 5</span>
      </>
    );
  }
  return <span className="whitespace-pre-wrap">{String(value)}</span>;
}

/** A value as one line of text (for the extracted value kept beside a correction). */
function plainValue(field: string, value: unknown): string {
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && value.length === 0)) {
    return "not stated";
  }
  if (Array.isArray(value)) return value.map(String).join("; ");
  if (field === "incident_type") return INCIDENT_TYPE_LABELS[value as IncidentType] ?? String(value);
  if (isSeverity(field)) return `${String(value)} of 5`;
  return String(value);
}

/** Where the value came from: a link to the passage for reports, the row for the log. */
function Location({ evidence, label }: { evidence: FieldEvidence; label: string }) {
  const text = evidenceLocation(evidence);
  if (evidence.source === "report" && evidence.document_id && evidence.chunk_id) {
    return (
      <Link
        href={viewerHref(evidence.document_id, evidence.chunk_id, evidence.page ?? null)}
        className="text-xs underline underline-offset-2 hover:text-foreground"
      >
        {text}
        <span className="sr-only"> (open the source passage for {label.toLowerCase()})</span>
      </Link>
    );
  }
  if (evidence.source === "csv" && evidence.document_id) {
    return (
      <Link href={`/documents/${evidence.document_id}`} className="text-xs underline underline-offset-2 hover:text-foreground">
        {text}
      </Link>
    );
  }
  return <span className="text-xs">{text}</span>;
}

function Quote({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return <q className="block text-sm text-foreground [quotes:none]">{`“${text}”`}</q>;
}

function SourceEvidence({ evidence, label }: { evidence: FieldEvidence; label: string }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
        {evidence.confidence && <ConfidenceBadge confidence={evidence.confidence} />}
        <Location evidence={evidence} label={label} />
      </div>
      {evidence.items ? (
        <ul className="flex flex-col gap-1">
          {evidence.items
            .filter((item) => item.quote)
            .map((item, i) => (
              <li key={i}>
                <Quote text={item.quote} />
              </li>
            ))}
        </ul>
      ) : (
        <Quote text={evidence.quote} />
      )}
      {evidence.confidence === "low" && !evidence.quote && !evidence.items?.some((i) => i.quote) && (
        <p className="text-xs text-muted-foreground">No supporting quote was found in the source.</p>
      )}
    </div>
  );
}

function Evidence({ field, evidence }: { field: string; evidence: FieldEvidence | undefined }) {
  if (!evidence) return <span className="text-xs text-muted-foreground">No source</span>;
  const label = FIELD_LABELS[field] ?? field;
  if (evidence.source !== "reviewer") return <SourceEvidence evidence={evidence} label={label} />;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <CorrectedBadge />
        {evidence.corrected_at && <time dateTime={evidence.corrected_at}>{evidence.corrected_at.slice(0, 10)}</time>}
      </div>
      <div className="rounded-md border border-dashed p-2 text-xs text-muted-foreground">
        <p className="text-foreground">Extracted value: {plainValue(field, evidence.original)}</p>
        {evidence.original_evidence && (
          <div className="mt-1">
            <SourceEvidence evidence={evidence.original_evidence} label={`the extracted ${label.toLowerCase()}`} />
          </div>
        )}
      </div>
    </div>
  );
}

/** Every extracted field, grouped, with its evidence and computed confidence. */
export function IncidentFields({ incident }: { incident: IncidentDetail }) {
  return (
    <div className="flex flex-col gap-6">
      {FIELD_GROUPS.map((group) => (
        <table key={group.title} className="w-full table-fixed border-collapse text-sm">
          <caption className="mb-2 text-left text-sm font-semibold">{group.title}</caption>
          <thead className="sr-only">
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Value</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {group.fields.map((field) => (
              <tr key={field} className="border-t align-top">
                <th scope="row" className="w-36 py-2 pr-3 text-left font-normal text-muted-foreground">
                  {FIELD_LABELS[field]}
                </th>
                <td className={isList(field) || field === "summary" ? "py-2 pr-3" : "py-2 pr-3 break-words"}>
                  <Value field={field} value={incident[field as keyof IncidentDetail]} />
                </td>
                <td className="w-[45%] py-2">
                  <Evidence field={field} evidence={incident.evidence[field]} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}
