"use client";

import { type FormEvent, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  type Correction,
  correctionFrom,
  type Draft,
  draftFrom,
  FIELD_GROUPS,
  FIELD_LABELS,
  hasChanges,
  INCIDENT_TYPE_LABELS,
  type IncidentDetail,
  LIST_FIELDS,
  LONG_TEXT_FIELDS,
  SEVERITY_FIELDS,
} from "@/lib/incidents";
import { cn } from "@/lib/utils";

const CONTROL =
  "w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm dark:bg-input/30";

type SiteOption = { id: string; name: string };

const isList = (field: string) => (LIST_FIELDS as readonly string[]).includes(field);
const isSeverity = (field: string) => (SEVERITY_FIELDS as readonly string[]).includes(field);

/**
 * Correct an incident's values. Only changed fields are sent; the extracted values
 * are kept by the server. The incident ID identifies the incident across its
 * sources, so it isn't editable here.
 */
export function IncidentEditForm({
  incident,
  sites,
  onSubmit,
  onCancel,
  saving,
}: {
  incident: IncidentDetail;
  sites: SiteOption[];
  onSubmit: (body: Correction) => void;
  onCancel: () => void;
  saving: boolean;
}) {
  const [draft, setDraft] = useState<Draft>(() => draftFrom(incident));
  const [unchanged, setUnchanged] = useState(false);
  const id = useId();
  const set = (name: keyof Draft) => (event: { target: { value: string } }) => {
    setUnchanged(false);
    setDraft((d) => ({ ...d, [name]: event.target.value }));
  };

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = correctionFrom(incident, draft);
    if (!hasChanges(body)) {
      setUnchanged(true);
      return;
    }
    onSubmit(body);
  }

  function control(field: string) {
    const fieldId = `${id}-${field}`;
    if (field === "incident_ref") {
      return (
        <p className="text-sm">
          {incident.incident_ref ?? "None"}{" "}
          <span className="text-xs text-muted-foreground">(identifies the incident across its sources; not editable)</span>
        </p>
      );
    }
    if (field === "site") {
      return (
        <select id={fieldId} className={cn(CONTROL, "h-8")} value={draft.site_id} onChange={set("site_id")}>
          <option value="">
            {incident.site && !incident.site_id ? `${incident.site} (as written, no match)` : "Not stated"}
          </option>
          {sites.map((site) => (
            <option key={site.id} value={site.id}>
              {site.name}
            </option>
          ))}
        </select>
      );
    }
    if (field === "incident_type") {
      return (
        <select id={fieldId} className={cn(CONTROL, "h-8")} value={draft.incident_type} onChange={set("incident_type")}>
          <option value="">Not stated</option>
          {Object.entries(INCIDENT_TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      );
    }
    if (isSeverity(field)) {
      const name = field as (typeof SEVERITY_FIELDS)[number];
      return (
        <select id={fieldId} className={cn(CONTROL, "h-8 w-32")} value={draft[name]} onChange={set(name)}>
          <option value="">Not stated</option>
          {[1, 2, 3, 4, 5].map((n) => (
            <option key={n} value={String(n)}>
              {n}
            </option>
          ))}
        </select>
      );
    }
    if (field === "incident_date") {
      return <Input id={fieldId} type="date" className="w-44" value={draft.incident_date} onChange={set("incident_date")} />;
    }
    const name = field as keyof Draft;
    if (isList(field) || LONG_TEXT_FIELDS.has(field)) {
      return (
        <>
          <textarea
            id={fieldId}
            className={cn(CONTROL, "min-h-20 py-1.5")}
            rows={isList(field) ? 3 : 4}
            value={draft[name]}
            onChange={set(name)}
            aria-describedby={isList(field) ? `${fieldId}-hint` : undefined}
          />
          {isList(field) && (
            <p id={`${fieldId}-hint`} className="text-xs text-muted-foreground">
              One per line.
            </p>
          )}
        </>
      );
    }
    return <Input id={fieldId} value={draft[name]} onChange={set(name)} />;
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6" aria-label="Correct incident" noValidate>
      {FIELD_GROUPS.map((group) => (
        <fieldset key={group.title} className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-semibold">{group.title}</legend>
          {group.fields.map((field) => (
            <div key={field} className="grid gap-1.5 sm:grid-cols-[9rem_minmax(0,1fr)] sm:items-start">
              {field === "incident_ref" ? (
                <span className="pt-1.5 text-sm text-muted-foreground">{FIELD_LABELS[field]}</span>
              ) : (
                <Label htmlFor={`${id}-${field}`} className="pt-1.5 font-normal text-muted-foreground">
                  {FIELD_LABELS[field]}
                </Label>
              )}
              <div className="flex flex-col gap-1">{control(field)}</div>
            </div>
          ))}
        </fieldset>
      ))}

      <div className="grid gap-1.5 border-t pt-4 sm:grid-cols-[9rem_minmax(0,1fr)] sm:items-start">
        <Label htmlFor={`${id}-reason`} className="pt-1.5 font-normal text-muted-foreground">
          Reason (optional)
        </Label>
        <Input
          id={`${id}-reason`}
          value={draft.reason}
          onChange={set("reason")}
          maxLength={500}
          placeholder="e.g. Investigation report revision B"
        />
      </div>

      {unchanged && (
        <p role="alert" className="text-sm text-destructive">
          Nothing has changed yet. Edit a value, or cancel.
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? "Saving…" : "Save corrections"}
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
