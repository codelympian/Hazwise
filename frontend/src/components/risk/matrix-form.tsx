"use client";

import { type FormEvent, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  type Matrix,
  type MatrixDraft,
  matrixDraftFrom,
  type MatrixUpdate,
  matrixUpdateFrom,
  previewCells,
} from "@/lib/risk";
import { cn } from "@/lib/utils";

import { MatrixGrid } from "./matrix-grid";

const AREA =
  "w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1.5 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30";

const SEVERITY_FIELDS = [
  ["people", "People"],
  ["environment", "Environment"],
  ["asset", "Asset"],
] as const;

/**
 * Edit the whole matrix: level definitions and the score band of each risk level.
 * The preview bands the grid as you type, so a gap or an overlap shows before saving;
 * the server still checks the matrix as a whole (ADR-055).
 */
export function MatrixForm({
  matrix,
  onSubmit,
  onCancel,
  saving,
  problems,
}: {
  matrix: Matrix;
  onSubmit: (body: MatrixUpdate) => void;
  onCancel: () => void;
  saving: boolean;
  problems: string[];
}) {
  const [draft, setDraft] = useState<MatrixDraft>(() => matrixDraftFrom(matrix));
  const id = useId();

  function setItem<K extends "severity" | "likelihood">(kind: K, index: number, field: string, value: string) {
    setDraft((d) => ({
      ...d,
      [kind]: d[kind].map((item, i) => (i === index ? { ...item, [field]: value } : item)),
    }));
  }
  function setBand(index: number, field: "min" | "max", value: string) {
    setDraft((d) => ({
      ...d,
      bands: d.bands.map((band, i) => (i === index ? { ...band, [field]: Number(value) } : band)),
    }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit(matrixUpdateFrom(matrix, draft));
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-8" aria-label="Edit risk matrix" noValidate>
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 text-sm font-semibold">Score bands</legend>
        <p className="text-sm text-muted-foreground">
          Score = severity × likelihood. Every score must land in exactly one band. 17, 18 and 19 can&apos;t occur, so a
          gap between 16 and 20 is fine.
        </p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {draft.bands.map((band, index) => (
            <div key={band.level} className="flex flex-col gap-1.5 rounded-lg border p-3">
              <span className="text-sm font-medium">{band.level}</span>
              <div className="flex items-center gap-2">
                <Label htmlFor={`${id}-band-${index}-min`} className="sr-only">
                  {band.level}: lowest score
                </Label>
                <Input
                  id={`${id}-band-${index}-min`}
                  type="number"
                  min={1}
                  max={25}
                  inputMode="numeric"
                  className="w-20"
                  value={Number.isNaN(band.min) ? "" : band.min}
                  onChange={(e) => setBand(index, "min", e.target.value)}
                />
                <span aria-hidden>to</span>
                <Label htmlFor={`${id}-band-${index}-max`} className="sr-only">
                  {band.level}: highest score
                </Label>
                <Input
                  id={`${id}-band-${index}-max`}
                  type="number"
                  min={1}
                  max={25}
                  inputMode="numeric"
                  className="w-20"
                  value={Number.isNaN(band.max) ? "" : band.max}
                  onChange={(e) => setBand(index, "max", e.target.value)}
                />
              </div>
            </div>
          ))}
        </div>
        <MatrixGrid
          caption="Preview: how these bands level each cell"
          severity={draft.severity}
          likelihood={draft.likelihood}
          cells={previewCells(draft.bands)}
        />
      </fieldset>

      <fieldset className="flex flex-col gap-4">
        <legend className="mb-1 text-sm font-semibold">Severity levels</legend>
        {draft.severity.map((item, index) => (
          <fieldset key={item.level} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-2">
            <legend className="px-1 font-mono text-sm">Severity {item.level}</legend>
            <div className="flex flex-col gap-1.5 sm:col-span-2">
              <Label htmlFor={`${id}-s${item.level}-label`} className="font-normal text-muted-foreground">
                Label
              </Label>
              <Input
                id={`${id}-s${item.level}-label`}
                value={item.label}
                onChange={(e) => setItem("severity", index, "label", e.target.value)}
                className="max-w-xs"
              />
            </div>
            {SEVERITY_FIELDS.map(([field, name]) => (
              <div key={field} className={cn("flex flex-col gap-1.5", field === "asset" && "sm:col-span-2")}>
                <Label htmlFor={`${id}-s${item.level}-${field}`} className="font-normal text-muted-foreground">
                  {name}
                </Label>
                <textarea
                  id={`${id}-s${item.level}-${field}`}
                  rows={2}
                  className={AREA}
                  value={item[field]}
                  onChange={(e) => setItem("severity", index, field, e.target.value)}
                />
              </div>
            ))}
          </fieldset>
        ))}
      </fieldset>

      <fieldset className="flex flex-col gap-4">
        <legend className="mb-1 text-sm font-semibold">Likelihood levels</legend>
        {draft.likelihood.map((item, index) => (
          <fieldset key={item.level} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-[14rem_minmax(0,1fr)]">
            <legend className="px-1 font-mono text-sm">Likelihood {item.level}</legend>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-l${item.level}-label`} className="font-normal text-muted-foreground">
                Label
              </Label>
              <Input
                id={`${id}-l${item.level}-label`}
                value={item.label}
                onChange={(e) => setItem("likelihood", index, "label", e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-l${item.level}-description`} className="font-normal text-muted-foreground">
                Description
              </Label>
              <textarea
                id={`${id}-l${item.level}-description`}
                rows={2}
                className={AREA}
                value={item.description}
                onChange={(e) => setItem("likelihood", index, "description", e.target.value)}
              />
            </div>
          </fieldset>
        ))}
      </fieldset>

      <div className="flex max-w-xl flex-col gap-1.5">
        <Label htmlFor={`${id}-reason`} className="font-normal text-muted-foreground">
          Reason (optional)
        </Label>
        <Input
          id={`${id}-reason`}
          value={draft.reason}
          onChange={(e) => setDraft((d) => ({ ...d, reason: e.target.value }))}
          maxLength={500}
          placeholder="e.g. Company risk standard, revision 4"
        />
      </div>

      {problems.length > 0 && (
        <div role="alert" className="rounded-lg border border-destructive/40 p-3 text-sm text-destructive">
          <p className="font-medium">The matrix wasn&apos;t saved:</p>
          <ul className="mt-1 list-disc pl-5">
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? "Saving…" : "Save matrix"}
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
