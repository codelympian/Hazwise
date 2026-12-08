"use client";

import { Plus, Trash2 } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiError } from "@/lib/api/client";
import {
  activitiesBody,
  type Assessment,
  editLineText,
  emptyLine,
  type LineDraft,
  lineDraftsFrom,
  lineProblems,
  METHOD_LABELS,
  type Permit,
  STALE_MESSAGE,
  useSaveActivities,
  useUpdateAssessment,
} from "@/lib/assessments";
import type { Taxonomy } from "@/lib/risk";
import { cn } from "@/lib/utils";

import { CHECK, CONTROL } from "./badges";
import { DetailsForm } from "./details-form";

const MAX_LINES = 30;
const MAX_PERMITS = 10;
const NONE = "none";

/** Turn a failed save into a message: 409 reloads the latest version, anything else is shown. */
export function failure(error: Error): string {
  if (error instanceof ApiError && error.status === 409) return STALE_MESSAGE;
  return error.message;
}

export function LockedNote({ assessment }: { assessment: Assessment }) {
  if (assessment.permissions.can_edit) return null;
  const reason =
    assessment.status !== "draft"
      ? "This assessment has been submitted, so its inputs can't change."
      : assessment.run_status === "queued" || assessment.run_status === "running"
        ? "The analysis is running. You can edit again when it finishes."
        : "Only the author or an admin can change this draft.";
  return <p className="text-sm text-muted-foreground">{reason}</p>;
}

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "Not set");

// ------------------------------------------------------------------ 1. details

export function DetailsStep({ assessment, onDone }: { assessment: Assessment; onDone: () => void }) {
  const update = useUpdateAssessment(assessment.id);
  const [error, setError] = useState<string | null>(null);

  if (!assessment.permissions.can_edit) {
    return (
      <>
        <LockedNote assessment={assessment} />
        <dl className="grid max-w-2xl grid-cols-[10rem_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Job title</dt>
          <dd>{assessment.title}</dd>
          <dt className="text-muted-foreground">Site or area</dt>
          <dd>{assessment.site ?? "Not set"}</dd>
          <dt className="text-muted-foreground">What the job involves</dt>
          <dd className="whitespace-pre-wrap">{assessment.description || "Not given"}</dd>
          <dt className="text-muted-foreground">Planned start</dt>
          <dd>{when(assessment.planned_start)}</dd>
          <dt className="text-muted-foreground">Planned end</dt>
          <dd>{when(assessment.planned_end)}</dd>
        </dl>
      </>
    );
  }
  return (
    <DetailsForm
      assessment={assessment}
      saving={update.isPending}
      submitLabel="Save and continue"
      serverError={error}
      onSubmit={(values) => {
        setError(null);
        update.mutate(
          { expected_version: assessment.version, ...values },
          {
            onSuccess: () => {
              toast.success("Job details saved.");
              onDone();
            },
            onError: (e) => {
              if (e instanceof ApiError && e.status === 409) toast.error(STALE_MESSAGE);
              else setError(e.message);
            },
          },
        );
      }}
    />
  );
}

// ------------------------------------------------------------------ 2. activities

export function ActivitiesStep({
  assessment,
  taxonomy,
  onDone,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  onDone: () => void;
}) {
  const saved = assessment.activities;
  const [lines, setLines] = useState<LineDraft[]>(() =>
    saved.length > 0 ? lineDraftsFrom(saved) : [emptyLine()],
  );
  const [problems, setProblems] = useState<string[]>([]);
  const save = useSaveActivities(assessment.id);
  const editable = assessment.permissions.can_edit;

  const dirty = JSON.stringify(activitiesBody(lines)) !== JSON.stringify(activitiesBody(lineDraftsFrom(saved)));
  const savedById = new Map(saved.map((l) => [l.id, l]));
  const change = (key: string, patch: (line: LineDraft) => LineDraft) =>
    setLines((all) => all.map((line) => (line.key === key ? patch(line) : line)));

  function submit(e: React.SyntheticEvent, continueAfter: boolean) {
    e.preventDefault();
    const found = lineProblems(lines);
    if (activitiesBody(lines).length === 0) found.push("Add at least one activity.");
    setProblems(found);
    if (found.length > 0) return;
    save.mutate(
      { expected_version: assessment.version, activities: activitiesBody(lines) },
      {
        onSuccess: (result) => {
          const toCheck = result.activities.filter((l) => l.activity !== null && !l.mapping_confirmed).length;
          if (toCheck > 0) {
            toast.success(`Activities saved. Check and confirm ${toCheck === 1 ? "the match" : `${toCheck} matches`} below.`);
          } else {
            toast.success("Activities saved.");
            if (continueAfter) onDone();
          }
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 422) setProblems([err.message]);
          else toast.error(failure(err));
        },
      },
    );
  }

  if (!editable) {
    return (
      <>
        <LockedNote assessment={assessment} />
        <ActivityTable assessment={assessment} />
      </>
    );
  }

  return (
    <form onSubmit={(e) => submit(e, true)} noValidate className="flex flex-col gap-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        One line per activity, in your own words. When you save, each line is matched to the activity catalogue (by
        name and synonyms first, then by AI). Check each match: the rules only use confirmed activities. Zone and time
        window let the rules tell whether two activities happen in the same place at the same time; a blank zone or
        window is treated as overlapping, and the finding says so.
      </p>
      {assessment.mapping_error && (
        <p role="status" className="rounded-md border border-warning-foreground/30 bg-warning px-3 py-2 text-sm text-warning-foreground">
          {assessment.mapping_error}
        </p>
      )}
      {problems.length > 0 && (
        <div role="alert" className="rounded-md border border-destructive/30 px-3 py-2 text-sm text-destructive">
          <ul className="list-inside list-disc">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      <ol className="flex flex-col gap-3">
        {lines.map((line, i) => (
          <li key={line.key}>
            <LineEditor
              number={i + 1}
              line={line}
              savedLine={savedById.get(line.key)}
              taxonomy={taxonomy}
              onChange={(patch) => change(line.key, patch)}
              onRemove={lines.length > 1 ? () => setLines((all) => all.filter((l) => l.key !== line.key)) : undefined}
            />
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={lines.length >= MAX_LINES}
          onClick={() => setLines((all) => [...all, emptyLine()])}
        >
          <Plus className="size-3.5" aria-hidden /> Add activity
        </Button>
        <span className="text-xs text-muted-foreground">Up to {MAX_LINES} lines.</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t pt-4">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving and matching…" : "Save and continue"}
        </Button>
        <Button type="button" variant="outline" disabled={save.isPending} onClick={(e) => submit(e, false)}>
          Save
        </Button>
        {dirty && !save.isPending && <span className="text-sm text-muted-foreground">Unsaved changes</span>}
      </div>
    </form>
  );
}

function LineEditor({
  number,
  line,
  savedLine,
  taxonomy,
  onChange,
  onRemove,
}: {
  number: number;
  line: LineDraft;
  savedLine: Assessment["activities"][number] | undefined;
  taxonomy: Taxonomy;
  onChange: (patch: (line: LineDraft) => LineDraft) => void;
  onRemove?: () => void;
}) {
  const id = useId();
  const textUnchanged = savedLine !== undefined && line.raw_text.trim() === savedLine.raw_text.trim();
  const candidates = textUnchanged && line.activity_code === null ? (savedLine?.candidates ?? []) : [];
  const method =
    textUnchanged && savedLine?.activity?.code === line.activity_code ? savedLine?.mapping_method : "manual";
  const needsCheck = line.activity_code !== null && !line.confirmed;

  return (
    <fieldset
      className={cn("flex flex-col gap-3 rounded-lg border p-3", needsCheck && "border-warning-foreground/50")}
    >
      <legend className="px-1 text-sm font-medium">Activity {number}</legend>
      <div className="flex items-end gap-2">
        <div className="flex flex-1 flex-col gap-1.5">
          <Label htmlFor={`${id}-text`}>What is being done</Label>
          <Input
            id={`${id}-text`}
            value={line.raw_text}
            maxLength={300}
            placeholder="e.g. Welding on the tank roof"
            onChange={(e) => onChange((l) => editLineText(l, e.target.value))}
          />
        </div>
        {onRemove && (
          <Button type="button" variant="ghost" size="icon" onClick={onRemove} aria-label={`Remove activity ${number}`}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        )}
      </div>

      {line.saved_text === null || !textUnchanged ? (
        <p className="text-xs text-muted-foreground">Matched to the catalogue when you save.</p>
      ) : (
        <div className="flex flex-col gap-2 rounded-md bg-muted/50 p-2.5">
          {candidates.length > 0 && (
            <p className="text-sm">
              This line names more than one activity ({candidates.map((c) => c.name).join(" or ")}). Choose one, or
              split it into separate lines.
            </p>
          )}
          {line.activity_code === null && candidates.length === 0 && (
            <p className="text-sm">
              No catalogue activity matched. Choose one if it fits; otherwise this line isn&apos;t analysed.
            </p>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-activity`}>Catalogue activity</Label>
              <Select
                value={line.activity_code ?? NONE}
                onValueChange={(v) =>
                  onChange((l) => ({ ...l, activity_code: v === NONE ? null : v, confirmed: v !== NONE }))
                }
              >
                <SelectTrigger id={`${id}-activity`} size="sm" className="w-64">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE}>Not in the catalogue</SelectItem>
                  {taxonomy.activities.map((a) => (
                    <SelectItem key={a.code} value={a.code}>
                      {a.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {line.activity_code !== null && (
              <label className="flex min-h-8 items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className={CHECK}
                  checked={line.confirmed}
                  onChange={(e) => onChange((l) => ({ ...l, confirmed: e.target.checked }))}
                />
                This match is right
              </label>
            )}
          </div>
          {line.activity_code !== null && method && (
            <p className="text-xs text-muted-foreground">
              Matched by {METHOD_LABELS[method]}
              {needsCheck && ". Not confirmed yet: tick the box to confirm it, or choose another activity."}
            </p>
          )}
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-zone`}>Zone</Label>
          <Input
            id={`${id}-zone`}
            value={line.zone}
            maxLength={120}
            placeholder="e.g. Tank farm B"
            onChange={(e) => onChange((l) => ({ ...l, zone: e.target.value }))}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-start`}>Start</Label>
          <Input
            id={`${id}-start`}
            type="datetime-local"
            value={line.start_time}
            onChange={(e) => onChange((l) => ({ ...l, start_time: e.target.value }))}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-end`}>End</Label>
          <Input
            id={`${id}-end`}
            type="datetime-local"
            value={line.end_time}
            onChange={(e) => onChange((l) => ({ ...l, end_time: e.target.value }))}
          />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-notes`}>Notes</Label>
        <Input
          id={`${id}-notes`}
          value={line.notes}
          maxLength={1000}
          onChange={(e) => onChange((l) => ({ ...l, notes: e.target.value }))}
        />
      </div>
    </fieldset>
  );
}

export function ActivityTable({ assessment }: { assessment: Assessment }) {
  if (assessment.activities.length === 0) {
    return <p className="text-sm text-muted-foreground">No activities listed.</p>;
  }
  return (
    <div className="overflow-x-auto" role="region" aria-label="Activities" tabIndex={0}>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left">
            <th scope="col" className="py-2 pr-3 font-medium">#</th>
            <th scope="col" className="py-2 pr-3 font-medium">Activity as written</th>
            <th scope="col" className="py-2 pr-3 font-medium">Catalogue activity</th>
            <th scope="col" className="py-2 pr-3 font-medium">Zone</th>
            <th scope="col" className="py-2 pr-3 font-medium">Window</th>
          </tr>
        </thead>
        <tbody>
          {assessment.activities.map((l) => (
            <tr key={l.id} className="border-b align-top">
              <td className="py-2 pr-3 font-mono">{l.position + 1}</td>
              <td className="py-2 pr-3">
                {l.raw_text}
                {l.notes && <span className="block text-xs text-muted-foreground">{l.notes}</span>}
              </td>
              <td className="py-2 pr-3">
                {l.activity ? (
                  <>
                    {l.activity.name}
                    {!l.mapping_confirmed && <span className="block text-xs text-muted-foreground">not confirmed</span>}
                  </>
                ) : (
                  <span className="text-muted-foreground">Not in the catalogue</span>
                )}
              </td>
              <td className="py-2 pr-3">{l.zone ?? <span className="text-muted-foreground">Not given</span>}</td>
              <td className="py-2 pr-3">
                {l.start_time || l.end_time ? (
                  `${when(l.start_time)} – ${when(l.end_time)}`
                ) : (
                  <span className="text-muted-foreground">Not given</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ 3. controls and permits

export function ControlsStep({
  assessment,
  taxonomy,
  onDone,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  onDone: () => void;
}) {
  const [checks, setChecks] = useState<string[]>(assessment.controls_in_place);
  const [existing, setExisting] = useState(assessment.existing_controls);
  const [permits, setPermits] = useState<Permit[]>(assessment.permits);
  const [problem, setProblem] = useState<string | null>(null);
  const update = useUpdateAssessment(assessment.id);
  const id = useId();
  const names = new Map(taxonomy.controls.map((c) => [c.code, c.name]));

  if (!assessment.permissions.can_edit) {
    return (
      <>
        <LockedNote assessment={assessment} />
        <div className="flex flex-col gap-3 text-sm">
          <div>
            <h3 className="font-medium">Safeguard checks confirmed</h3>
            {assessment.controls_in_place.length === 0 ? (
              <p className="text-muted-foreground">None confirmed.</p>
            ) : (
              <ul className="list-inside list-disc">
                {assessment.controls_in_place.map((c) => (
                  <li key={c}>{names.get(c) ?? c}</li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <h3 className="font-medium">Other controls in place</h3>
            <p className="whitespace-pre-wrap">{assessment.existing_controls || "None given."}</p>
          </div>
          <div>
            <h3 className="font-medium">Permits</h3>
            {assessment.permits.length === 0 ? (
              <p className="text-muted-foreground">None listed.</p>
            ) : (
              <ul className="list-inside list-disc">
                {assessment.permits.map((p, i) => (
                  <li key={i}>
                    {p.type}
                    {p.reference && ` (${p.reference})`}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </>
    );
  }

  const checksChanged = [...checks].sort().join() !== [...assessment.controls_in_place].sort().join();

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = permits
      .map((p) => ({ type: p.type.trim(), reference: (p.reference ?? "").trim() }))
      .filter((p) => p.type || p.reference);
    if (cleaned.some((p) => !p.type)) {
      setProblem("Give each permit a type, or remove it.");
      return;
    }
    setProblem(null);
    update.mutate(
      { expected_version: assessment.version, controls_in_place: checks, existing_controls: existing.trim(), permits: cleaned },
      {
        onSuccess: () => {
          toast.success("Controls and permits saved.");
          onDone();
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 422) setProblem(err.message);
          else toast.error(failure(err));
        },
      },
    );
  }

  return (
    <form onSubmit={submit} noValidate className="flex max-w-3xl flex-col gap-5">
      {problem && (
        <p role="alert" className="rounded-md border border-destructive/30 px-3 py-2 text-sm text-destructive">
          {problem}
        </p>
      )}
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">Safeguard checks already done for this job</legend>
        <p className="text-xs text-muted-foreground">
          Some rules fire only when a check isn&apos;t confirmed (for example, no gas test before hot work). Tick only
          what is actually done.
        </p>
        <div className="grid gap-2 sm:grid-cols-2">
          {taxonomy.controls.map((c) => (
            <label key={c.code} className="flex items-start gap-2 rounded-md border p-2 text-sm">
              <input
                type="checkbox"
                className={cn(CHECK, "mt-0.5")}
                checked={checks.includes(c.code)}
                onChange={(e) =>
                  setChecks((all) => (e.target.checked ? [...all, c.code] : all.filter((x) => x !== c.code)))
                }
              />
              <span>
                {c.name}
                <span className="block text-xs text-muted-foreground">{c.description}</span>
              </span>
            </label>
          ))}
        </div>
        {checksChanged && assessment.run_status === "done" && (
          <p className="text-sm text-warning-foreground">
            Changing the checks changes what the rules see: the current findings are cleared and the analysis must be
            run again.
          </p>
        )}
      </fieldset>

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-existing`}>Other controls in place</Label>
        <textarea
          id={`${id}-existing`}
          className={cn(CONTROL, "min-h-20 py-1.5")}
          rows={3}
          maxLength={4000}
          value={existing}
          onChange={(e) => setExisting(e.target.value)}
          aria-describedby={`${id}-existing-hint`}
        />
        <p id={`${id}-existing-hint`} className="text-xs text-muted-foreground">
          Recorded with the assessment and shown to the reviewer. Only a reviewer can lower a finding&apos;s residual risk.
        </p>
      </div>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">Permits for this job</legend>
        {permits.length === 0 && <p className="text-sm text-muted-foreground">No permits listed.</p>}
        {permits.map((p, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-permit-${i}-type`} className="font-normal">
                Permit {i + 1} type
              </Label>
              <Input
                id={`${id}-permit-${i}-type`}
                className="w-56"
                maxLength={60}
                value={p.type}
                placeholder="e.g. Hot work permit"
                onChange={(e) => setPermits((all) => all.map((x, j) => (j === i ? { ...x, type: e.target.value } : x)))}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-permit-${i}-ref`} className="font-normal">
                Reference
              </Label>
              <Input
                id={`${id}-permit-${i}-ref`}
                className="w-44"
                maxLength={60}
                value={p.reference ?? ""}
                onChange={(e) =>
                  setPermits((all) => all.map((x, j) => (j === i ? { ...x, reference: e.target.value } : x)))
                }
              />
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove permit ${i + 1}`}
              onClick={() => setPermits((all) => all.filter((_, j) => j !== i))}
            >
              <Trash2 className="size-4" aria-hidden />
            </Button>
          </div>
        ))}
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={permits.length >= MAX_PERMITS}
            onClick={() => setPermits((all) => [...all, { type: "", reference: "" }])}
          >
            <Plus className="size-3.5" aria-hidden /> Add permit
          </Button>
        </div>
      </fieldset>

      <div className="border-t pt-4">
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? "Saving…" : "Save and continue"}
        </Button>
      </div>
    </form>
  );
}
