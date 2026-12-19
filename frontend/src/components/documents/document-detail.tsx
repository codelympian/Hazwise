"use client";

import { ArrowLeft, ExternalLink, RefreshCw, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { API_URL } from "@/lib/api/client";
import { DOC_TYPE_LABELS, useChunks, useDocument, useReprocessDocument } from "@/lib/documents";
import { useTechnicalDetails } from "@/lib/session";

import { StatusBadge, SyntheticBadge } from "./badges";
import { ExtractionNote } from "./extraction-note";
import { MetadataTable } from "./metadata-table";

const CHUNK_PAGE = 10;

export function DocumentDetail({ id }: { id: string }) {
  const { data: doc, isPending, error, refetch } = useDocument(id);
  const reprocess = useReprocessDocument(id);
  const [offset, setOffset] = useState(0);
  // The chunk list is a technical detail (ADR-090): the API refuses it otherwise.
  const technical = useTechnicalDetails();
  const chunks = useChunks(id, offset, technical && doc?.status === "ready");

  if (isPending) {
    return (
      <div role="status" className="flex flex-col gap-4" aria-busy="true" aria-label="Loading document">
        <Skeleton className="h-8 w-96" />
        <Skeleton className="h-64 w-full" />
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

  function onReprocess() {
    reprocess.mutate(undefined, {
      onSuccess: () => toast.success("Reprocessing started."),
      onError: (e) => toast.error(e.message),
    });
  }

  const busy = doc.status === "uploaded" || doc.status === "processing";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Link href="/documents" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden /> Documents
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight">{doc.title ?? doc.filename}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <StatusBadge status={doc.status} />
              <span>{DOC_TYPE_LABELS[doc.doc_type]}</span>
              <span>·</span>
              <span className="font-mono">{doc.filename}</span>
              {doc.page_count !== null && <span>· {doc.page_count} pages</span>}
              {doc.is_synthetic && <SyntheticBadge />}
            </div>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" asChild>
              <a href={`${API_URL}/documents/${doc.id}/file`} target="_blank" rel="noopener noreferrer">
                <ExternalLink className="size-3.5" aria-hidden /> Open original
              </a>
            </Button>
            {/* Admins and the document's uploader (ADR-090). */}
            {doc.can_reprocess && (
              <Button variant="outline" size="sm" onClick={onReprocess} disabled={busy || reprocess.isPending}>
                <RefreshCw className="size-3.5" aria-hidden /> Reprocess
              </Button>
            )}
          </div>
        </div>
      </div>

      {doc.status === "failed" && (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden />
          <AlertTitle>Processing failed</AlertTitle>
          <AlertDescription>{doc.error ?? "No reason was recorded."}</AlertDescription>
        </Alert>
      )}
      {doc.status === "ready" && <ExtractionNote note={doc.extraction_note} />}
      {busy && (
        <p className="text-sm text-muted-foreground" role="status">
          This document is being processed. This page updates automatically.
        </p>
      )}

      <div className={technical ? "grid gap-6 xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]" : "max-w-3xl"}>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Metadata</CardTitle>
            <CardDescription>Each value shows where it came from. Missing values are never guessed.</CardDescription>
          </CardHeader>
          <CardContent>
            {doc.status === "ready" ? (
              <MetadataTable metadata={doc.metadata} />
            ) : (
              <p className="text-sm text-muted-foreground">Available once processing has finished.</p>
            )}
          </CardContent>
        </Card>

        {technical && (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Chunks</CardTitle>
              <CardDescription>
                The sections the assistant searches. Each starts with its header path and stays under the model&apos;s
                512-token limit.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {doc.status !== "ready" ? (
                <p className="text-sm text-muted-foreground">No chunks yet.</p>
              ) : chunks.isPending ? (
                <Skeleton className="h-48 w-full" />
              ) : chunks.isError ? (
                <LoadError what="the chunks" error={chunks.error} onRetry={() => void chunks.refetch()} />
              ) : (
                <>
                  <ol className="flex flex-col gap-3">
                    {chunks.data.items.map((chunk) => (
                      <li key={chunk.id} className="rounded-md border p-3">
                        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                          <span className="font-medium text-foreground">{chunk.header}</span>
                          <span className="font-mono tabular-nums">
                            #{chunk.chunk_index + 1}
                            {chunk.page_start !== null &&
                              ` · p.${chunk.page_start}${chunk.page_end !== chunk.page_start ? `–${chunk.page_end}` : ""}`}
                            {chunk.token_count !== null && ` · ${chunk.token_count} tokens`}
                          </span>
                        </div>
                        <p className="text-sm whitespace-pre-wrap">{chunk.body}</p>
                      </li>
                    ))}
                  </ol>
                  {chunks.data.total > CHUNK_PAGE && (
                    <div className="flex items-center justify-end gap-2 text-sm">
                      <span className="text-muted-foreground tabular-nums">
                        {offset + 1}–{Math.min(offset + CHUNK_PAGE, chunks.data.total)} of {chunks.data.total}
                      </span>
                      <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(offset - CHUNK_PAGE)}>
                        Previous
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={offset + CHUNK_PAGE >= chunks.data.total}
                        onClick={() => setOffset(offset + CHUNK_PAGE)}
                      >
                        Next
                      </Button>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
