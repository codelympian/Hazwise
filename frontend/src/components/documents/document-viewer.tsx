"use client";

import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useEffect, useRef } from "react";

import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { API_URL } from "@/lib/api/client";
import { type Chunk, DOC_TYPE_LABELS, useAllChunks, useDocument } from "@/lib/documents";
import { cn } from "@/lib/utils";

import { SyntheticBadge } from "./badges";

function pageLabel(chunk: Chunk): string | null {
  if (chunk.page_start === null) return null;
  return chunk.page_end && chunk.page_end !== chunk.page_start
    ? `Pages ${chunk.page_start}–${chunk.page_end}`
    : `Page ${chunk.page_start}`;
}

/** Pair each chunk with a page heading when its page label differs from the last one. */
export function withPageBreaks(chunks: Chunk[]): { chunk: Chunk; pageHeading: string | null }[] {
  let previous: string | null = null;
  return chunks.map((chunk) => {
    const label = pageLabel(chunk);
    const pageHeading = label !== null && label !== previous ? label : null;
    if (label !== null) previous = label;
    return { chunk, pageHeading };
  });
}

/** The chunk to open at: the cited chunk if given, else the first one covering `page`. */
export function findTarget(chunks: Chunk[], chunkId: string | null, page: number | null): string | null {
  if (chunkId && chunks.some((c) => c.id === chunkId)) return chunkId;
  if (page !== null) {
    const hit = chunks.find(
      (c) => c.page_start !== null && c.page_start <= page && (c.page_end ?? c.page_start) >= page,
    );
    if (hit) return hit.id;
  }
  return null;
}

/**
 * Reads a document as its indexed passages, opened at the one an answer cited.
 * Works the same for PDF, DOCX, TXT and CSV, and shows exactly the text the
 * assistant was given.
 */
export function DocumentViewer({ id }: { id: string }) {
  const params = useSearchParams();
  const chunkId = params.get("chunk");
  const pageParam = params.get("page");
  const page = pageParam && /^\d+$/.test(pageParam) ? Number(pageParam) : null;

  const { data: doc, isPending, error, refetch } = useDocument(id);
  const chunks = useAllChunks(id, doc?.status === "ready");
  const target = chunks.data ? findTarget(chunks.data, chunkId, page) : null;
  const targetRef = useRef<HTMLElement>(null);

  useEffect(() => {
    targetRef.current?.scrollIntoView?.({ block: "center" });
    targetRef.current?.focus({ preventScroll: true });
  }, [target]);

  if (isPending) {
    return (
      <div role="status" className="flex flex-col gap-4" aria-busy="true" aria-label="Loading document">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (error || !doc) {
    return (
      <LoadError
        what="this document"
        error={error}
        onRetry={() => void refetch()}
        notFound={{
          text: "This document doesn't exist, or it belongs to another organization.",
          back: "/documents",
          backLabel: "Back to documents",
        }}
      />
    );
  }

  const originalHref = `${API_URL}/documents/${doc.id}/file${doc.file_type === "pdf" && page ? `#page=${page}` : ""}`;
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-3">
        <Link
          href={`/documents/${doc.id}`}
          className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-3.5" aria-hidden /> Document details
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight">{doc.title ?? doc.filename}</h1>
            <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <span>{DOC_TYPE_LABELS[doc.doc_type]}</span>·<span className="font-mono">{doc.filename}</span>
              {doc.is_synthetic && <SyntheticBadge />}
            </p>
          </div>
          <Button variant="outline" size="sm" asChild>
            <a href={originalHref} target="_blank" rel="noopener noreferrer">
              <ExternalLink className="size-3.5" aria-hidden />
              Open original{doc.file_type === "pdf" && page ? ` at page ${page}` : ""}
            </a>
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          The document as the assistant reads it: indexed passages in order, which overlap slightly.
          {target && " The cited passage is highlighted."}
        </p>
      </div>

      {doc.status !== "ready" && (
        <p className="text-sm text-muted-foreground">This document has no indexed text yet ({doc.status}).</p>
      )}
      {chunks.isPending && doc.status === "ready" && <Skeleton className="h-96 w-full" />}
      {/* Without this a failed load looked like an empty document. */}
      {chunks.isError && (
        <LoadError what="the document's passages" error={chunks.error} onRetry={() => void chunks.refetch()} />
      )}
      {chunks.data && (
        <div className="flex flex-col gap-3">
          {withPageBreaks(chunks.data).map(({ chunk, pageHeading }) => {
            const isTarget = chunk.id === target;
            return (
              <Fragment key={chunk.id}>
                {pageHeading && (
                  <div className="flex items-center gap-3 pt-2 text-xs font-medium text-muted-foreground">
                    <span>{pageHeading}</span>
                    <span className="h-px flex-1 bg-border" />
                  </div>
                )}
                <section
                  ref={isTarget ? targetRef : undefined}
                  tabIndex={isTarget ? -1 : undefined}
                  aria-label={isTarget ? "Cited passage" : undefined}
                  aria-current={isTarget ? "true" : undefined}
                  className={cn(
                    "scroll-mt-24 rounded-lg border p-4 outline-none",
                    isTarget ? "border-primary bg-primary/5 ring-2 ring-primary/30" : "bg-card",
                  )}
                >
                  <p className="mb-2 text-xs font-medium text-muted-foreground">
                    {chunk.section_path || chunk.header}
                    {isTarget && <span className="ml-2 text-primary">· Cited passage</span>}
                  </p>
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">{chunk.body}</p>
                </section>
              </Fragment>
            );
          })}
        </div>
      )}
    </div>
  );
}
