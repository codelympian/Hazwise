"use client";

import { CircleAlert, FileSearch, Info, ThumbsDown, ThumbsUp } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { excerptLine, FLAG_LABELS, type Message } from "@/lib/assistant";
import { cn } from "@/lib/utils";

import { AnswerMarkdown } from "./answer-markdown";

/** Split validated content into its two labelled sections. */
export function splitSections(content: string): { documents: string; analysis: string } | null {
  const docsMatch = /^##\s*From your documents\s*$/im.exec(content);
  if (!docsMatch) return null;
  const afterDocs = content.slice(docsMatch.index + docsMatch[0].length);
  const analysisMatch = /^##\s*Analysis\s*$/im.exec(afterDocs);
  if (!analysisMatch) return { documents: afterDocs.trim(), analysis: "" };
  return {
    documents: afterDocs.slice(0, analysisMatch.index).trim(),
    analysis: afterDocs.slice(analysisMatch.index + analysisMatch[0].length).trim(),
  };
}

type Props = {
  message: Message;
  activeRef: string | null;
  isActive: boolean;
  onCite: (ref: string) => void;
  onFeedback?: (rating: "up" | "down") => void;
  feedbackPending?: boolean;
};

function formatCost(cost: number | null): string {
  if (cost === null) return "cost unknown";
  if (cost === 0) return "$0";
  return cost < 0.01 ? `<$0.01` : `$${cost.toFixed(3)}`;
}

function usageLine(message: Message): string {
  if (message.model === null && message.input_tokens === null && message.latency_ms === null) return "";
  return [
    message.model,
    message.input_tokens !== null && `${message.input_tokens + (message.output_tokens ?? 0)} tokens`,
    message.provider && formatCost(message.cost_usd),
    message.latency_ms !== null && `${(message.latency_ms / 1000).toFixed(1)} s`,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function AssistantMessage({ message, activeRef, isActive, onCite, onFeedback, feedbackPending }: Props) {
  const validRefs = new Set(message.citations.map((c) => c.ref));
  const cite = (ref: string) => onCite(ref);
  const notes = message.flags.filter((f) => f in FLAG_LABELS);
  const searched = excerptLine(message);

  let body;
  if (message.answer_status === "error") {
    body = (
      <div role="alert" className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">
        <CircleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
        <p>{message.content}</p>
      </div>
    );
  } else if (message.answer_status === "insufficient_evidence") {
    body = (
      <div className="flex flex-col gap-2 rounded-lg border border-warning-foreground/20 bg-warning p-3 text-warning-foreground">
        <p className="flex items-center gap-2 text-sm font-semibold">
          <FileSearch className="size-4" aria-hidden /> Insufficient evidence
        </p>
        <AnswerMarkdown text={message.content} onCite={cite} activeRef={isActive ? activeRef : null} validRefs={validRefs} />
      </div>
    );
  } else {
    const sections = splitSections(message.content);
    body = sections ? (
      <div className="flex flex-col gap-3">
        <section aria-label="From your documents">
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">From your documents</h3>
          <AnswerMarkdown text={sections.documents} onCite={cite} activeRef={isActive ? activeRef : null} validRefs={validRefs} />
        </section>
        {sections.analysis && (
          <section aria-label="Analysis" className="rounded-lg border border-dashed p-3">
            <div className="mb-1 flex flex-wrap items-center gap-2">
              <h3 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">Analysis</h3>
              {/* Wraps at narrow widths instead of pushing the page sideways (WCAG 1.4.10). */}
              <Badge
                variant="outline"
                className="h-auto shrink text-[0.68rem] font-normal whitespace-normal text-muted-foreground"
              >
                AI reasoning · any controls are proposed, not approved
              </Badge>
            </div>
            <AnswerMarkdown text={sections.analysis} onCite={cite} activeRef={isActive ? activeRef : null} validRefs={validRefs} />
          </section>
        )}
      </div>
    ) : (
      <AnswerMarkdown text={message.content} onCite={cite} activeRef={isActive ? activeRef : null} validRefs={validRefs} />
    );
  }

  return (
    <article
      aria-label="Assistant answer"
      className={cn("flex flex-col gap-2 rounded-xl border bg-card p-4", isActive && "ring-1 ring-primary/30")}
    >
      {body}
      {searched && <p className="text-xs text-muted-foreground">{searched}</p>}
      {notes.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
          {notes.map((flag) => (
            <li key={flag} className="flex items-start gap-1.5">
              <Info className="mt-0.5 size-3 shrink-0" aria-hidden /> {FLAG_LABELS[flag]}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-2 text-xs text-muted-foreground">
        {/* The API sends model, tokens, cost and time only with technical details (ADR-075, ADR-090);
            otherwise they are null and this line is left out, rather than reading "cost unknown". */}
        <span>{usageLine(message)}</span>
        {onFeedback && message.answer_status !== "error" && (
          <span className="flex items-center gap-1">
            <span className="mr-1">Helpful?</span>
            <Button
              variant={message.feedback === "up" ? "secondary" : "ghost"}
              size="icon-xs"
              aria-label="Helpful"
              aria-pressed={message.feedback === "up"}
              disabled={feedbackPending}
              onClick={() => onFeedback("up")}
            >
              <ThumbsUp aria-hidden />
            </Button>
            <Button
              variant={message.feedback === "down" ? "secondary" : "ghost"}
              size="icon-xs"
              aria-label="Not helpful"
              aria-pressed={message.feedback === "down"}
              disabled={feedbackPending}
              onClick={() => onFeedback("down")}
            >
              <ThumbsDown aria-hidden />
            </Button>
          </span>
        )}
      </div>
    </article>
  );
}
