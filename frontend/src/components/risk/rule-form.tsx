"use client";

import { type FormEvent, type ReactNode, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  emptyRuleDraft,
  hasRuleChanges,
  levelOf,
  type Matrix,
  missingFields,
  type Partner,
  type Rule,
  type RuleCreate,
  ruleCreateFrom,
  type RuleDraft,
  ruleDraftFrom,
  type RuleUpdate,
  ruleUpdateFrom,
  SCALE,
  type Taxonomy,
} from "@/lib/risk";
import { cn } from "@/lib/utils";

import { RiskLevelBadge } from "./risk-level-badge";

const CONTROL =
  "w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm dark:bg-input/30";
const CHECK = "size-4 shrink-0 accent-primary disabled:opacity-50";

type Common = {
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
  onCancel: () => void;
  saving: boolean;
  /** The server's 422 problems, shown as a list. */
  problems: string[];
};
type Props =
  | (Common & { rule: Rule; onSubmit: (body: RuleUpdate) => void })
  | (Common & { rule?: undefined; onSubmit: (body: RuleCreate) => void });

/**
 * Create or edit a rule. Conditions are picked from the org's taxonomy, so a typo
 * can't make a rule that never fires. The server runs the same checks as the YAML
 * seeds and answers with every problem (ADR-055); this form doesn't repeat them.
 */
export function RuleForm(props: Props) {
  const { taxonomy, matrix, onCancel, saving, problems } = props;
  const editing = props.rule !== undefined;
  const [draft, setDraft] = useState<RuleDraft>(() => (props.rule ? ruleDraftFrom(props.rule) : emptyRuleDraft()));
  const [unchanged, setUnchanged] = useState(false);
  const [missing, setMissing] = useState<string[]>([]);
  const id = useId();

  function update(patch: Partial<RuleDraft>) {
    setUnchanged(false);
    setMissing([]);
    setDraft((d) => ({ ...d, ...patch }));
  }
  const text = (name: keyof RuleDraft) => (event: { target: { value: string } }) => update({ [name]: event.target.value });
  const toggle = (name: "activities_all" | "activities_any" | "controls_missing_any", code: string) =>
    update({
      [name]: draft[name].includes(code) ? draft[name].filter((c) => c !== code) : [...draft[name], code],
    });

  function submit(event: FormEvent) {
    event.preventDefault();
    const empty = missingFields(draft, { creating: !editing });
    setMissing(empty);
    if (empty.length > 0) return;
    if (props.rule) {
      const body = ruleUpdateFrom(props.rule, draft);
      if (!hasRuleChanges(body)) {
        setUnchanged(true);
        return;
      }
      props.onSubmit(body);
    } else {
      props.onSubmit(ruleCreateFrom(draft));
    }
  }

  const { score, level } = levelOf(matrix, draft.base_severity, draft.base_likelihood);
  const paired = draft.partner !== "none";
  const label = (kind: "severity" | "likelihood", n: number) =>
    matrix?.[kind].find((item) => item.level === n)?.label ?? "";

  return (
    <form onSubmit={submit} className="flex flex-col gap-6" aria-label={editing ? "Edit rule" : "New rule"} noValidate>
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 text-sm font-semibold">Rule</legend>
        <Row label="Code" htmlFor={editing ? undefined : `${id}-code`}>
          {editing ? (
            <p className="pt-1.5 font-mono text-sm">
              {draft.code} <span className="font-sans text-xs text-muted-foreground">(findings refer to it; not editable)</span>
            </p>
          ) : (
            <>
              <Input
                id={`${id}-code`}
                value={draft.code}
                onChange={text("code")}
                required
                maxLength={40}
                className="w-56 font-mono"
                aria-describedby={`${id}-code-hint`}
                placeholder="R-HW-FUEL-02"
              />
              <p id={`${id}-code-hint`} className="text-xs text-muted-foreground">
                Starts with R-, then capital letters or digits in parts joined by hyphens. It can&apos;t be changed later.
              </p>
            </>
          )}
        </Row>
        <Row label="Name" htmlFor={`${id}-name`}>
          <Input id={`${id}-name`} value={draft.name} onChange={text("name")} required maxLength={200} />
        </Row>
        <Row label="Hazard" htmlFor={`${id}-hazard`}>
          <select id={`${id}-hazard`} className={cn(CONTROL, "h-8")} value={draft.hazard} onChange={text("hazard")} required>
            <option value="">Choose the hazard this rule finds</option>
            {taxonomy.hazards.map((hazard) => (
              <option key={hazard.code} value={hazard.code}>
                {hazard.name}
              </option>
            ))}
          </select>
        </Row>
      </fieldset>

      <fieldset className="flex flex-col gap-4">
        <legend className="mb-1 text-sm font-semibold">When it fires</legend>
        <Checkboxes
          legend="The job includes all of these activities"
          items={taxonomy.activities}
          checked={draft.activities_all}
          onToggle={(code) => toggle("activities_all", code)}
        />

        <fieldset className="flex flex-col gap-2">
          <legend className="text-sm text-muted-foreground">And a second activity</legend>
          {(
            [
              ["any_of", "Another activity in the job is one of a list"],
              ["any_other", "Any other activity in the job (e.g. people working below a lift)"],
              ["none", "No second activity: the rule fires on a missing safeguard check"],
            ] as [Partner, string][]
          ).map(([value, description]) => (
            <label key={value} className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name={`${id}-partner`}
                className={CHECK}
                checked={draft.partner === value}
                onChange={() => update({ partner: value })}
              />
              {description}
            </label>
          ))}
        </fieldset>

        {draft.partner === "any_of" && (
          <Checkboxes
            legend="Another activity in the job is one of"
            items={taxonomy.activities}
            checked={draft.activities_any}
            onToggle={(code) => toggle("activities_any", code)}
          />
        )}

        <fieldset className="flex flex-col gap-2" aria-describedby={`${id}-conditions-hint`}>
          <legend className="text-sm text-muted-foreground">Between the two activities</legend>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className={CHECK}
              checked={paired && draft.same_zone}
              disabled={!paired}
              onChange={(e) => update({ same_zone: e.target.checked })}
            />
            Same zone
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className={CHECK}
              checked={paired && draft.time_overlap}
              disabled={!paired}
              onChange={(e) => update({ time_overlap: e.target.checked })}
            />
            Same time (overlapping time windows)
          </label>
          <p id={`${id}-conditions-hint`} className="text-xs text-muted-foreground">
            {paired
              ? "A blank zone or time window in a job counts as matching, and the finding says so (ADR-049)."
              : "Zone and time compare two activities, so they need a second activity."}
          </p>
        </fieldset>

        <Checkboxes
          legend="And any of these safeguard checks isn't confirmed (none ticked: no check needed)"
          items={taxonomy.controls}
          checked={draft.controls_missing_any}
          onToggle={(code) => toggle("controls_missing_any", code)}
        />
      </fieldset>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 text-sm font-semibold">Risk before controls</legend>
        <div className="flex flex-wrap items-end gap-4">
          {(["severity", "likelihood"] as const).map((kind) => {
            const name = kind === "severity" ? "base_severity" : "base_likelihood";
            return (
              <div key={kind} className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-${kind}`} className="font-normal text-muted-foreground">
                  {kind === "severity" ? "Severity" : "Likelihood"}
                </Label>
                <select
                  id={`${id}-${kind}`}
                  className={cn(CONTROL, "h-8 w-48")}
                  value={draft[name]}
                  onChange={(e) => update({ [name]: Number(e.target.value) })}
                >
                  {SCALE.map((n) => (
                    <option key={n} value={n}>
                      {n} {label(kind, n)}
                    </option>
                  ))}
                </select>
              </div>
            );
          })}
          <p className="flex items-center gap-2 pb-1 font-mono text-sm" aria-live="polite">
            Score {score} <RiskLevelBadge level={level} className="font-sans" />
          </p>
        </div>
      </fieldset>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1 text-sm font-semibold">Explanation</legend>
        <Row label="Why it matters" htmlFor={`${id}-rationale`}>
          <textarea
            id={`${id}-rationale`}
            className={cn(CONTROL, "min-h-20 py-1.5")}
            rows={3}
            value={draft.rationale}
            onChange={text("rationale")}
            required
            maxLength={2000}
          />
        </Row>
        <Row label="Suggested controls" htmlFor={`${id}-controls`}>
          <textarea
            id={`${id}-controls`}
            className={cn(CONTROL, "min-h-24 py-1.5")}
            rows={4}
            value={draft.suggested_controls}
            onChange={text("suggested_controls")}
            required
            aria-describedby={`${id}-controls-hint`}
          />
          <p id={`${id}-controls-hint`} className="text-xs text-muted-foreground">
            One per line, at least one.
          </p>
        </Row>
        <Row label="Status">
          <label className="flex items-center gap-2 pt-1.5 text-sm">
            <input
              type="checkbox"
              className={CHECK}
              checked={draft.is_active}
              onChange={(e) => update({ is_active: e.target.checked })}
            />
            Active (switched-off rules are kept, never deleted)
          </label>
        </Row>
        {editing && (
          <Row label="Reason (optional)" htmlFor={`${id}-reason`}>
            <Input
              id={`${id}-reason`}
              value={draft.reason}
              onChange={text("reason")}
              maxLength={500}
              placeholder="e.g. Two near misses during turnaround 2026"
            />
          </Row>
        )}
      </fieldset>

      {(missing.length > 0 || problems.length > 0) && (
        <div role="alert" className="rounded-lg border border-destructive/40 p-3 text-sm text-destructive">
          <p className="font-medium">The rule wasn&apos;t saved:</p>
          <ul className="mt-1 list-disc pl-5">
            {(missing.length > 0 ? missing : problems).map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      {unchanged && (
        <p role="alert" className="text-sm text-destructive">
          Nothing has changed yet. Edit a value, or cancel.
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? "Saving…" : editing ? "Save rule" : "Create rule"}
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** A labelled row. Without `htmlFor` the label is plain text (its control labels itself). */
function Row({ label, htmlFor, children }: { label: string; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-[9rem_minmax(0,1fr)] sm:items-start">
      {htmlFor ? (
        <Label htmlFor={htmlFor} className="pt-1.5 font-normal text-muted-foreground">
          {label}
        </Label>
      ) : (
        <span className="pt-1.5 text-sm text-muted-foreground">{label}</span>
      )}
      <div className="flex flex-col gap-1">{children}</div>
    </div>
  );
}

function Checkboxes({
  legend,
  items,
  checked,
  onToggle,
}: {
  legend: string;
  items: { code: string; name: string }[];
  checked: string[];
  onToggle: (code: string) => void;
}) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="text-sm text-muted-foreground">
        {legend} <span className="text-xs">({checked.length} chosen)</span>
      </legend>
      <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((item) => (
          <label key={item.code} className="flex items-center gap-2 text-sm">
            <input type="checkbox" className={CHECK} checked={checked.includes(item.code)} onChange={() => onToggle(item.code)} />
            {item.name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
