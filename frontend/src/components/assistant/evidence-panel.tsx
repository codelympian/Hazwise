"use client";

import { ChevronDown, ExternalLink, FileText } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { formatPages, scrollBehavior, type Source, viewerHref } from "@/lib/assistant";
import { DOC_TYPE_LABELS, type DocType } from "@/lib/documents";
import { cn } from "@/lib/utils";

type Props = {
  sources: Source[] | undefined;
  loading?: boolean;
  activeRef: string | null;
  onSelect: (ref: string) => void;
  /** True while the answer is still being written: nothing is "cited" yet. */
  streaming?: boolean;
};

function SourceCard({ source, active, onSelect }: { source: Source; active: boolean; onSelect: () => void }) {
  const [expanded, setExpanded] = useState(false);
  const open = expanded || active; // the selected source is always shown expanded
  const ref = useRef<HTMLLIElement>(null);

  useEffect(() => {
    if (active) ref.current?.scrollIntoView?.({ block: "nearest", behavior: scrollBehavior() });
  }, [active]);

  const pages = formatPages(source.page_start, source.page_end);
  const docType = DOC_TYPE_LABELS[source.doc_type as DocType] ?? source.doc_type;

  return (
    <li
      ref={ref}
      className={cn("rounded-lg border bg-card text-sm transition-colors", active && "border-primary ring-1 ring-primary/30")}
    >
      <button
        type="button"
        className="flex w-full items-start gap-2 p-3 text-left"
        aria-expanded={open}
        onClick={() => {
          setExpanded((e) => !e);
          onSelect();
        }}
      >
        <span className="mt-0.5 rounded border bg-muted px-1 font-mono text-[0.68rem] font-medium">{source.ref}</span>
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="truncate font-medium">{source.document_title}</span>
          <span className="truncate text-xs text-muted-foreground">
            {[docType, source.section, pages].filter(Boolean).join(" · ")}
          </span>
        </span>
        <ChevronDown className={cn("mt-1 size-3.5 shrink-0 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div className="flex flex-col gap-2 border-t px-3 pt-2 pb-3">
          {source.available ? (
            <p
              // Scrollable, so it must be reachable and readable by keyboard (WCAG 2.1.1).
              tabIndex={0}
              role="region"
              aria-label={`Passage ${source.ref} text`}
              className="max-h-64 overflow-y-auto rounded text-xs leading-relaxed whitespace-pre-wrap text-foreground/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {source.body}
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              This passage is no longer available (its document was reprocessed or removed).
            </p>
          )}
          {source.available && source.document_id && (
            <Link
              href={viewerHref(source.document_id, source.chunk_id, source.page_start)}
              className="flex w-fit items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              <ExternalLink className="size-3" aria-hidden />
              Open in document{pages ? ` at ${pages}` : ""}
            </Link>
          )}
        </div>
      )}
    </li>
  );
}

export function EvidencePanel({ sources, loading, activeRef, onSelect, streaming }: Props) {
  if (loading) {
    return (
      <div role="status" className="flex flex-col gap-2" aria-busy="true" aria-label="Loading sources">
        {Array.from({ length: 3 }, (_, i) => (
          <Skeleton key={i} className="h-16 w-full" />
        ))}
      </div>
    );
  }
  if (!sources || sources.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
        <FileText className="size-5" aria-hidden />
        Sources for an answer appear here: the exact passages it was based on.
      </div>
    );
  }
  const cited = sources.filter((s) => s.cited);
  const others = sources.filter((s) => !s.cited);
  const group = (title: string, items: Source[], badge?: string) =>
    items.length > 0 && (
      <section aria-label={title} className="flex flex-col gap-2">
        <h3 className="flex items-center gap-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          {title}
          {badge && (
            <Badge variant="outline" className="font-normal normal-case">
              {badge}
            </Badge>
          )}
        </h3>
        <ul className="flex flex-col gap-2">
          {items.map((s) => (
            <SourceCard key={s.chunk_id} source={s} active={activeRef === s.ref} onSelect={() => onSelect(s.ref)} />
          ))}
        </ul>
      </section>
    );
  return (
    <div className="flex flex-col gap-4">
      {streaming
        ? group("Retrieved passages", sources, "answer in progress")
        : (
          <>
            {group("Cited in the answer", cited)}
            {group(cited.length ? "Also retrieved, not cited" : "Retrieved passages", others)}
          </>
        )}
    </div>
  );
}
