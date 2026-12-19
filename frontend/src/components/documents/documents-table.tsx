"use client";

import { FileText } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  DOC_TYPE_LABELS,
  type DocType,
  type DocumentFilters,
  type DocumentStatus,
  STATUS_LABELS,
  useDocuments,
} from "@/lib/documents";
import { useTechnicalDetails } from "@/lib/session";

import { StatusBadge, SyntheticBadge } from "./badges";

const PAGE_SIZE = 25;
const ALL = "all";

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function DocumentsTable() {
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState<DocumentFilters>({ offset: 0, limit: PAGE_SIZE });
  const technical = useTechnicalDetails(); // the chunk count is a technical detail (ADR-090)

  // Debounce the search box so typing doesn't fire a request per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setFilters((f) => ({ ...f, q: search.trim() || undefined, offset: 0 })), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const { data, isPending, isError, refetch } = useDocuments(filters);
  const total = data?.total ?? 0;
  const page = Math.floor(filters.offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = Boolean(filters.q || filters.status || filters.doc_type);

  return (
    <section aria-label="Documents" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          placeholder="Search title or filename"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="h-8 w-full sm:w-64"
          aria-label="Search documents"
        />
        <Select
          value={filters.status ?? ALL}
          onValueChange={(v) => setFilters((f) => ({ ...f, status: v === ALL ? undefined : (v as DocumentStatus), offset: 0 }))}
        >
          <SelectTrigger size="sm" className="w-36" aria-label="Filter by status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All statuses</SelectItem>
            {Object.entries(STATUS_LABELS).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={filters.doc_type ?? ALL}
          onValueChange={(v) => setFilters((f) => ({ ...f, doc_type: v === ALL ? undefined : (v as DocType), offset: 0 }))}
        >
          <SelectTrigger size="sm" className="w-48" aria-label="Filter by document type">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All document types</SelectItem>
            {Object.entries(DOC_TYPE_LABELS).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{total} documents</span>
      </div>

      {isError ? (
        <div className="flex items-center justify-between rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive">
          Couldn&apos;t load documents.
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </div>
      ) : isPending ? (
        <div role="status" className="flex flex-col gap-2" aria-busy="true" aria-label="Loading documents">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : data.items.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-12 text-center">
          <FileText className="size-5 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium">{filtered ? "No documents match these filters" : "No documents yet"}</p>
          <p className="max-w-sm text-sm text-muted-foreground">
            {filtered ? "Try a different search or clear the filters." : "Upload a report, procedure, permit or JSA above to get started."}
          </p>
        </div>
      ) : (
        <div className="rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Document</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="hidden md:table-cell">Site</TableHead>
                <TableHead className="hidden lg:table-cell">Incident date</TableHead>
                {technical && <TableHead className="hidden text-right sm:table-cell">Chunks</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((doc) => (
                <TableRow key={doc.id}>
                  <TableCell className="max-w-[22rem]">
                    <Link href={`/documents/${doc.id}`} className="font-medium hover:underline">
                      <span className="line-clamp-1">{doc.title ?? doc.filename}</span>
                    </Link>
                    <div className="flex items-center gap-2 text-xs text-muted-foreground">
                      <span className="truncate font-mono">{doc.filename}</span>
                      <span className="shrink-0">· {formatSize(doc.size_bytes)}</span>
                      {doc.is_synthetic && <SyntheticBadge />}
                    </div>
                  </TableCell>
                  <TableCell className="text-sm">{DOC_TYPE_LABELS[doc.doc_type]}</TableCell>
                  <TableCell>
                    <StatusBadge status={doc.status} />
                  </TableCell>
                  <TableCell className="hidden max-w-[14rem] truncate text-sm md:table-cell">{doc.site ?? "—"}</TableCell>
                  <TableCell className="hidden text-sm tabular-nums lg:table-cell">{doc.incident_date ?? "—"}</TableCell>
                  {technical && (
                    <TableCell className="hidden text-right text-sm tabular-nums sm:table-cell">
                      {doc.status === "ready" ? (doc.chunk_count ?? "—") : "—"}
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <span className="text-muted-foreground tabular-nums">
            Page {page} of {pages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => setFilters((f) => ({ ...f, offset: f.offset - PAGE_SIZE }))}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= pages}
            onClick={() => setFilters((f) => ({ ...f, offset: f.offset + PAGE_SIZE }))}
          >
            Next
          </Button>
        </div>
      )}
    </section>
  );
}
