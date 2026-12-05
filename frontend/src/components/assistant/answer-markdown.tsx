"use client";

import Markdown, { type Components } from "react-markdown";

import { cn } from "@/lib/utils";

/** `[S1]` markers become in-page links, which the `a` renderer turns into chips. */
const CITATION = /\[(S\d+)\]/g;

type Props = {
  text: string;
  onCite?: (ref: string) => void;
  activeRef?: string | null;
  /** Refs that passed validation. Others render as plain text (e.g. while streaming). */
  validRefs?: ReadonlySet<string>;
};

export function CitationChip({
  refId,
  active,
  onClick,
}: {
  refId: string;
  active?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Show source ${refId}`}
      aria-pressed={active}
      className={cn(
        "mx-0.5 inline-flex h-4.5 items-center rounded border px-1 align-baseline font-mono text-[0.68rem] leading-none font-medium transition-colors",
        active
          ? "border-primary bg-primary text-primary-foreground"
          : "border-border bg-muted text-foreground hover:border-primary/60",
      )}
    >
      {refId}
    </button>
  );
}

/**
 * Model output rendered as markdown, safely: react-markdown builds React elements
 * from a syntax tree and never injects HTML. Raw HTML in the text is dropped
 * (`skipHtml`), and link URLs pass through its default `javascript:`-stripping filter.
 */
export function AnswerMarkdown({ text, onCite, activeRef, validRefs }: Props) {
  const source = text.replace(CITATION, (match, ref: string) =>
    !validRefs || validRefs.has(ref) ? `[${ref}](#cite-${ref})` : match,
  );
  const components: Components = {
    a: ({ href, children }) => {
      if (href?.startsWith("#cite-")) {
        const ref = href.slice("#cite-".length);
        // The model can write a `#cite-` link itself; only validated refs become chips.
        if (validRefs && !validRefs.has(ref)) return <>{children}</>;
        return <CitationChip refId={ref} active={activeRef === ref} onClick={() => onCite?.(ref)} />;
      }
      return (
        <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="underline underline-offset-2">
          {children}
        </a>
      );
    },
    p: ({ children }) => <p className="leading-relaxed [&:not(:first-child)]:mt-2">{children}</p>,
    ul: ({ children }) => <ul className="mt-1 flex list-disc flex-col gap-1.5 pl-5">{children}</ul>,
    ol: ({ children }) => <ol className="mt-1 flex list-decimal flex-col gap-1.5 pl-5">{children}</ol>,
    li: ({ children }) => <li className="leading-relaxed">{children}</li>,
    h1: ({ children }) => <p className="mt-3 font-semibold">{children}</p>,
    h2: ({ children }) => <p className="mt-3 font-semibold">{children}</p>,
    h3: ({ children }) => <p className="mt-3 font-semibold">{children}</p>,
    h4: ({ children }) => <p className="mt-3 font-semibold">{children}</p>,
    strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
    code: ({ children }) => <code className="rounded bg-muted px-1 font-mono text-[0.85em]">{children}</code>,
    img: () => null, // never load remote images named by model output
  };
  return (
    <div className="text-sm">
      <Markdown components={components} skipHtml>
        {source}
      </Markdown>
    </div>
  );
}
