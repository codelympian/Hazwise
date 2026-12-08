"use client";

import { Check, Pencil, X } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiError } from "@/lib/api/client";
import {
  type Assessment,
  eventLabel,
  type Finding,
  type FindingReviewIn,
  type StepId,
  useReviewFinding,
  useSignOff,
  useSubmitAssessment,
} from "@/lib/assessments";
import { levelOf, type Matrix, type Taxonomy } from "@/lib/risk";
import { cn } from "@/lib/utils";

import { CONTROL } from "./badges";
import { FindingCard } from "./findings";
import { failure } from "./setup-steps";

const UNSET = "unset";

export function ReviewStep({
  assessment,
  taxonomy,
  matrix,
  goTo,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
  goTo: (step: StepId) => void;
}) {
  const a = assessment;
  return (
    <div className="flex flex-col gap-6">
      <ReviewBody assessment={a} taxonomy={taxonomy} matrix={matrix} goTo={goTo} />
      <AuditTrail assessment={a} />
    </div>
  );
}

function ReviewBody({
  assessment,
  taxonomy,
  matrix,
  goTo,
}: {
  assessment: Assessment;
  taxonomy: Taxonomy;
  matrix: Matrix | undefined;
  goTo: (step: StepId) => void;
}) {
  const a = assessment;
  if (a.status === "draft") return <SubmitPanel assessment={a} goTo={goTo} />;

  if (a.status === "reviewed") {
    return (
      <div className="flex flex-col gap-4">
        <div className="rounded-md border border-success/30 bg-success/10 px-3 py-2 text-sm">
          <p className="font-medium">
            Signed off by {a.reviewer?.full_name ?? "a reviewer"}
            {a.reviewed_at && (
              <>
                {" "}
                on <time dateTime={a.reviewed_at}>{new Date(a.reviewed_at).toLocaleString()}</time>
              </>
            )}
            .
          </p>
          {a.sign_off_note && <p>Note: {a.sign_off_note}</p>}
          <p className="text-muted-foreground">
            Sign-off records that a competent person reviewed these findings. It is not a statement that the job is
            safe, and it does not replace the permit-to-work process.
          </p>
        </div>
        {a.findings.map((f) => (
          <FindingCard key={f.id} finding={f} assessment={a} taxonomy={taxonomy} />
        ))}
      </div>
    );
  }

  // in_review
  if (!a.permissions.can_review) {
    return (
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          Submitted and waiting for review. An HSE reviewer or an admin who didn&apos;t write the assessment accepts,
          edits or rejects each finding and signs off (four eyes).
        </p>
        {a.findings.map((f) => (
          <FindingCard key={f.id} finding={f} assessment={a} taxonomy={taxonomy} />
        ))}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm" role="status" aria-live="polite">
        {a.pending_count === 0
          ? "Every finding has a decision. You can sign off below."
          : `${a.pending_count} of ${a.findings.length} ${a.findings.length === 1 ? "finding needs" : "findings need"} a decision.`}
      </p>
      <p className="max-w-3xl text-sm text-muted-foreground">
        Accept a finding as it is, edit it (wording, proposed controls, or a lower residual risk with a reason), or
        reject it with a reason. AI-suggested findings are used only if you accept or edit them.
      </p>
      {a.findings.map((f) => (
        <FindingCard key={f.id} finding={f} assessment={a} taxonomy={taxonomy}>
          <ReviewControls finding={f} assessment={a} matrix={matrix} />
        </FindingCard>
      ))}
      <SignOffPanel assessment={a} />
    </div>
  );
}

/** Who did what, newest first, from the audit log (spec §7.4 step 8). */
export function AuditTrail({ assessment }: { assessment: Assessment }) {
  const titles = new Map(assessment.findings.map((f) => [f.id, f.title]));
  return (
    <section aria-labelledby="audit-heading" className="flex flex-col gap-2 border-t pt-4">
      <h3 id="audit-heading" className="font-semibold">
        Audit trail
      </h3>
      {assessment.history.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing recorded yet.</p>
      ) : (
        <ol className="flex flex-col gap-1.5 text-sm">
          {assessment.history.map((event, i) => (
            <li key={`${event.created_at}-${i}`} className="flex flex-wrap gap-x-2">
              <time dateTime={event.created_at} className="font-mono text-xs leading-5 text-muted-foreground">
                {new Date(event.created_at).toLocaleString()}
              </time>
              <span>
                <span className="font-medium">{event.actor?.full_name ?? "A former user"}</span>:{" "}
                {eventLabel(event, titles)}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function SubmitPanel({ assessment, goTo }: { assessment: Assessment; goTo: (step: StepId) => void }) {
  const submit = useSubmitAssessment(assessment.id);
  const a = assessment;
  if (a.run_status !== "done") {
    return (
      <div className="flex flex-col items-start gap-2 text-sm">
        <p className="text-muted-foreground">Run the analysis before submitting it for review.</p>
        <Button size="sm" variant="outline" onClick={() => goTo("run")}>
          Go to Run analysis
        </Button>
      </div>
    );
  }
  return (
    <div className="flex max-w-3xl flex-col items-start gap-3 text-sm">
      <p>
        When you submit, the inputs and findings are frozen. An HSE reviewer or an admin who isn&apos;t you then
        accepts, edits or rejects each finding and signs off (four eyes). Every decision is written to the audit log.
      </p>
      {a.permissions.can_submit ? (
        <Button
          disabled={submit.isPending}
          onClick={() =>
            submit.mutate(a.version, {
              onSuccess: () => toast.success("Submitted for review."),
              onError: (e) => toast.error(failure(e)),
            })
          }
        >
          {submit.isPending ? "Submitting…" : "Submit for review"}
        </Button>
      ) : (
        <p className="text-muted-foreground">Waiting for the author to submit it for review.</p>
      )}
    </div>
  );
}

type Mode = null | "edit" | "reject";

export function ReviewControls({
  finding,
  assessment,
  matrix,
}: {
  finding: Finding;
  assessment: Assessment;
  matrix: Matrix | undefined;
}) {
  const [mode, setMode] = useState<Mode>(null);
  const [changing, setChanging] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const decided = finding.review_status !== "pending";
  const review = useReviewFinding(assessment.id);

  function send(body: Omit<FindingReviewIn, "expected_version">, done: string) {
    setProblem(null);
    review.mutate(
      { findingId: finding.id, body: { ...body, expected_version: assessment.version } },
      {
        onSuccess: () => {
          toast.success(done);
          setMode(null);
          setChanging(false);
        },
        onError: (e) => {
          if (e instanceof ApiError && e.status === 422) setProblem(e.message);
          else toast.error(failure(e));
        },
      },
    );
  }

  return (
    <div className="flex flex-col gap-3 border-t pt-3">
      {problem && (
        <p role="alert" className="text-sm text-destructive">
          {problem}
        </p>
      )}
      {mode === null && decided && !changing && (
        <div>
          <Button size="sm" variant="ghost" onClick={() => setChanging(true)}>
            Change decision
          </Button>
        </div>
      )}
      {mode === null && (!decided || changing) && (
        <div className="flex flex-wrap gap-2" role="group" aria-label={`Decision on ${finding.title}`}>
          <Button size="sm" disabled={review.isPending} onClick={() => send({ decision: "accept" }, "Finding accepted.")}>
            <Check className="size-3.5" aria-hidden /> Accept
          </Button>
          <Button size="sm" variant="outline" disabled={review.isPending} onClick={() => setMode("edit")}>
            <Pencil className="size-3.5" aria-hidden /> Edit
          </Button>
          <Button size="sm" variant="outline" disabled={review.isPending} onClick={() => setMode("reject")}>
            <X className="size-3.5" aria-hidden /> Reject
          </Button>
        </div>
      )}
      {mode === "reject" && (
        <RejectForm
          saving={review.isPending}
          onCancel={() => setMode(null)}
          onSubmit={(note) => send({ decision: "reject", note }, "Finding rejected.")}
        />
      )}
      {mode === "edit" && (
        <EditForm
          finding={finding}
          matrix={matrix}
          saving={review.isPending}
          onCancel={() => setMode(null)}
          onSubmit={(body) => send({ decision: "edit", ...body }, "Finding edited.")}
          setProblem={setProblem}
        />
      )}
    </div>
  );
}

function RejectForm({
  saving,
  onSubmit,
  onCancel,
}: {
  saving: boolean;
  onSubmit: (note: string) => void;
  onCancel: () => void;
}) {
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const id = useId();
  return (
    <form
      noValidate
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (!note.trim()) {
          setMissing(true);
          return;
        }
        onSubmit(note.trim());
      }}
    >
      <Label htmlFor={`${id}-note`}>
        Why reject it? <span className="text-muted-foreground">(required)</span>
      </Label>
      <textarea
        id={`${id}-note`}
        className={cn(CONTROL, "min-h-16 py-1.5")}
        rows={2}
        maxLength={1000}
        value={note}
        autoFocus
        aria-invalid={missing || undefined}
        aria-describedby={missing ? `${id}-error` : undefined}
        onChange={(e) => setNote(e.target.value)}
      />
      {missing && (
        <p id={`${id}-error`} className="text-sm text-destructive">
          Say why the finding is rejected.
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" variant="destructive" disabled={saving}>
          {saving ? "Saving…" : "Reject finding"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

type EditBody = Pick<
  FindingReviewIn,
  "title" | "description" | "suggested_controls" | "residual_severity" | "residual_likelihood" | "residual_reason" | "note"
>;

/** Only the changed fields are sent; residual only both values together, never above inherent. */
export function editBody(
  finding: Finding,
  draft: { title: string; description: string; controls: string; severity: string; likelihood: string; reason: string; note: string },
): { body: EditBody; problem: string | null } {
  const body: EditBody = {};
  const title = draft.title.trim();
  const description = draft.description.trim();
  const controls = draft.controls
    .split("\n")
    .map((c) => c.trim())
    .filter(Boolean);
  if (!title) return { body, problem: "The title can't be empty." };
  if (!description) return { body, problem: "The description can't be empty." };
  if (title !== finding.title) body.title = title;
  if (description !== finding.description) body.description = description;
  if (controls.join("\n") !== finding.suggested_controls.join("\n")) body.suggested_controls = controls;

  const s = draft.severity === UNSET ? null : Number(draft.severity);
  const l = draft.likelihood === UNSET ? null : Number(draft.likelihood);
  const reason = draft.reason.trim();
  if ((s === null) !== (l === null)) return { body, problem: "Set both residual severity and likelihood." };
  if (s !== null && l !== null) {
    const inherent = finding.inherent;
    if (!inherent) return { body, problem: "Only a scored finding has a residual risk." };
    if (s > inherent.severity || l > inherent.likelihood) {
      return { body, problem: "Residual risk can't be higher than the inherent risk." };
    }
    if (!reason) return { body, problem: "Give a reason for the residual risk." };
    const same =
      finding.residual?.severity === s && finding.residual?.likelihood === l && (finding.residual_reason ?? "") === reason;
    if (!same) {
      body.residual_severity = s;
      body.residual_likelihood = l;
      body.residual_reason = reason;
    }
  }
  if (Object.keys(body).length === 0) return { body, problem: "Nothing changed. Accept the finding instead, or change something." };
  if (draft.note.trim()) body.note = draft.note.trim();
  return { body, problem: null };
}

function EditForm({
  finding,
  matrix,
  saving,
  onSubmit,
  onCancel,
  setProblem,
}: {
  finding: Finding;
  matrix: Matrix | undefined;
  saving: boolean;
  onSubmit: (body: EditBody) => void;
  onCancel: () => void;
  setProblem: (p: string | null) => void;
}) {
  const [draft, setDraft] = useState({
    title: finding.title,
    description: finding.description,
    controls: finding.suggested_controls.join("\n"),
    severity: finding.residual ? String(finding.residual.severity) : UNSET,
    likelihood: finding.residual ? String(finding.residual.likelihood) : UNSET,
    reason: finding.residual_reason ?? "",
    note: "",
  });
  const id = useId();
  const set = (name: keyof typeof draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setDraft((d) => ({ ...d, [name]: e.target.value }));
  const inherent = finding.inherent;
  const preview =
    inherent && draft.severity !== UNSET && draft.likelihood !== UNSET
      ? levelOf(matrix, Number(draft.severity), Number(draft.likelihood))
      : null;

  return (
    <form
      noValidate
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        const { body, problem } = editBody(finding, draft);
        setProblem(problem);
        if (!problem) onSubmit(body);
      }}
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-title`}>Title</Label>
        <Input id={`${id}-title`} value={draft.title} maxLength={300} onChange={set("title")} autoFocus />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-description`}>Description</Label>
        <textarea
          id={`${id}-description`}
          className={cn(CONTROL, "min-h-20 py-1.5")}
          rows={4}
          maxLength={4000}
          value={draft.description}
          onChange={set("description")}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-controls`}>Proposed additional controls</Label>
        <textarea
          id={`${id}-controls`}
          className={cn(CONTROL, "min-h-16 py-1.5")}
          rows={3}
          value={draft.controls}
          onChange={set("controls")}
          aria-describedby={`${id}-controls-hint`}
        />
        <p id={`${id}-controls-hint`} className="text-xs text-muted-foreground">
          One per line.
        </p>
      </div>
      {inherent && (
        <fieldset className="flex flex-col gap-2 rounded-md border p-3">
          <legend className="px-1 text-sm font-medium">Residual risk with the existing controls</legend>
          <p className="text-xs text-muted-foreground">
            Optional. Lower only, never above the inherent S{inherent.severity} × L{inherent.likelihood}, and with a
            reason.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <ScaleSelect
              id={`${id}-severity`}
              label="Severity"
              max={inherent.severity}
              value={draft.severity}
              onChange={(v) => setDraft((d) => ({ ...d, severity: v }))}
            />
            <ScaleSelect
              id={`${id}-likelihood`}
              label="Likelihood"
              max={inherent.likelihood}
              value={draft.likelihood}
              onChange={(v) => setDraft((d) => ({ ...d, likelihood: v }))}
            />
            {preview && (
              <p className="pb-1.5 text-sm" aria-live="polite">
                Score {preview.score}
                {preview.level ? `, ${preview.level}` : ""}
              </p>
            )}
          </div>
          <Label htmlFor={`${id}-reason`}>Reason</Label>
          <textarea
            id={`${id}-reason`}
            className={cn(CONTROL, "min-h-16 py-1.5")}
            rows={2}
            maxLength={1000}
            value={draft.reason}
            onChange={set("reason")}
          />
        </fieldset>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-note`}>Note for the record (optional)</Label>
        <Input id={`${id}-note`} value={draft.note} maxLength={1000} onChange={set("note")} />
      </div>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? "Saving…" : "Save edit"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ScaleSelect({
  id,
  label,
  max,
  value,
  onChange,
}: {
  id: string;
  label: string;
  max: number;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id={id} size="sm" className="w-32">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={UNSET}>Not set</SelectItem>
          {Array.from({ length: max }, (_, i) => i + 1).map((n) => (
            <SelectItem key={n} value={String(n)}>
              {n}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function SignOffPanel({ assessment }: { assessment: Assessment }) {
  const [note, setNote] = useState("");
  const signOff = useSignOff(assessment.id);
  const id = useId();
  const ready = assessment.permissions.can_sign_off;
  return (
    <section aria-labelledby={`${id}-heading`} className="flex flex-col gap-2 rounded-lg border p-4">
      <h3 id={`${id}-heading`} className="font-semibold">
        Sign off
      </h3>
      <p className="text-sm text-muted-foreground">
        Signing off records that you reviewed every finding. It doesn&apos;t state that the job is safe.
      </p>
      <Label htmlFor={`${id}-note`}>Sign-off note (optional)</Label>
      <textarea
        id={`${id}-note`}
        className={cn(CONTROL, "min-h-16 py-1.5")}
        rows={2}
        maxLength={1000}
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          disabled={!ready || signOff.isPending}
          aria-describedby={ready ? undefined : `${id}-why`}
          onClick={() =>
            signOff.mutate(
              { expected_version: assessment.version, note: note.trim() || null },
              {
                onSuccess: () => toast.success("Signed off. The review is in the audit log."),
                onError: (e) => toast.error(failure(e)),
              },
            )
          }
        >
          {signOff.isPending ? "Signing off…" : "Sign off assessment"}
        </Button>
        {!ready && (
          <span id={`${id}-why`} className="text-sm text-muted-foreground">
            Decide every finding first.
          </span>
        )}
      </div>
    </section>
  );
}
