"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { type Assessment, fromLocalInput, toLocalInput } from "@/lib/assessments";
import { cn } from "@/lib/utils";

import { CONTROL } from "./badges";

export type DetailsValues = {
  title: string;
  site: string | null;
  description: string;
  planned_start: string | null;
  planned_end: string | null;
};

type Draft = { title: string; site: string; description: string; planned_start: string; planned_end: string };

function draftFrom(a: Assessment | undefined): Draft {
  return {
    title: a?.title ?? "",
    site: a?.site ?? "",
    description: a?.description ?? "",
    planned_start: toLocalInput(a?.planned_start ?? null),
    planned_end: toLocalInput(a?.planned_end ?? null),
  };
}

/** Step 1. Used to create an assessment and to edit a draft's details. */
export function DetailsForm({
  assessment,
  onSubmit,
  saving,
  submitLabel,
  serverError,
}: {
  assessment?: Assessment;
  onSubmit: (values: DetailsValues) => void;
  saving: boolean;
  submitLabel: string;
  serverError?: string | null;
}) {
  const [draft, setDraft] = useState<Draft>(() => draftFrom(assessment));
  const [problems, setProblems] = useState<string[]>([]);
  const id = useId();
  const set = (name: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setDraft((d) => ({ ...d, [name]: e.target.value }));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const found: string[] = [];
    if (!draft.title.trim()) found.push("Give the job a title.");
    const start = fromLocalInput(draft.planned_start);
    const end = fromLocalInput(draft.planned_end);
    if (start && end && end <= start) found.push("The planned end must be after the start.");
    setProblems(found);
    if (found.length > 0) return;
    onSubmit({
      title: draft.title.trim(),
      site: draft.site.trim() || null,
      description: draft.description.trim(),
      planned_start: start,
      planned_end: end,
    });
  }

  const shown = [...problems, ...(serverError ? [serverError] : [])];

  return (
    <form onSubmit={submit} noValidate className="flex max-w-2xl flex-col gap-4">
      {shown.length > 0 && (
        <div role="alert" className="rounded-md border border-destructive/30 px-3 py-2 text-sm text-destructive">
          <ul className="list-inside list-disc">
            {shown.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-title`}>
          Job title <span className="text-muted-foreground">(required)</span>
        </Label>
        <Input
          id={`${id}-title`}
          value={draft.title}
          onChange={set("title")}
          maxLength={200}
          required
          aria-invalid={problems.some((p) => p.includes("title")) || undefined}
          placeholder="e.g. Replace valve on fuel line 3"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-site`}>Site or area</Label>
        <Input id={`${id}-site`} value={draft.site} onChange={set("site")} maxLength={200} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-description`}>What the job involves</Label>
        <textarea
          id={`${id}-description`}
          className={cn(CONTROL, "min-h-24 py-1.5")}
          rows={4}
          maxLength={4000}
          value={draft.description}
          onChange={set("description")}
        />
      </div>
      <fieldset className="flex flex-wrap gap-4">
        <legend className="mb-1.5 text-sm font-medium">Planned window (optional)</legend>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-start`} className="font-normal">
            Start
          </Label>
          <Input
            id={`${id}-start`}
            type="datetime-local"
            className="w-56"
            value={draft.planned_start}
            onChange={set("planned_start")}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-end`} className="font-normal">
            End
          </Label>
          <Input
            id={`${id}-end`}
            type="datetime-local"
            className="w-56"
            value={draft.planned_end}
            onChange={set("planned_end")}
          />
        </div>
      </fieldset>
      <div>
        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}
