"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";

export type DocumentItem = components["schemas"]["DocumentOut"];
export type DocumentDetail = components["schemas"]["DocumentDetailOut"];
export type DocumentStatus = components["schemas"]["DocumentStatus"];
export type DocType = components["schemas"]["DocType"];
export type MetadataField = components["schemas"]["MetadataFieldOut"];
export type Chunk = components["schemas"]["ChunkOut"];

export const MAX_UPLOAD_MB = 20;
export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".txt", ".csv"] as const;
const POLL_MS = 2000;

export const DOC_TYPE_LABELS: Record<DocType, string> = {
  incident_report: "Incident report",
  near_miss: "Near miss",
  procedure: "Procedure",
  permit: "Permit",
  jsa: "JSA",
  corrective_action_log: "Corrective action log",
  incident_log: "Incident log",
  other: "Other",
};

export const STATUS_LABELS: Record<DocumentStatus, string> = {
  uploaded: "Queued",
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
};

const isBusy = (status: DocumentStatus) => status === "uploaded" || status === "processing";

/** Client-side pre-check for fast feedback. The server re-validates by content. */
export function checkFile(file: { name: string; size: number }): string | null {
  const dot = file.name.lastIndexOf(".");
  const ext = dot === -1 ? "" : file.name.slice(dot).toLowerCase();
  if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(ext)) {
    return `${file.name}: unsupported type. Use PDF, DOCX, TXT or CSV.`;
  }
  if (file.size === 0) return `${file.name}: the file is empty.`;
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `${file.name}: larger than ${MAX_UPLOAD_MB} MB.`;
  return null;
}

export type DocumentFilters = {
  status?: DocumentStatus;
  doc_type?: DocType;
  q?: string;
  offset: number;
  limit: number;
};

export const documentKeys = {
  all: ["documents"] as const,
  list: (filters: DocumentFilters) => ["documents", "list", filters] as const,
  detail: (id: string) => ["documents", "detail", id] as const,
  chunks: (id: string, offset: number) => ["documents", "chunks", id, offset] as const,
};

export function useDocuments(filters: DocumentFilters) {
  return useQuery({
    queryKey: documentKeys.list(filters),
    queryFn: async () => unwrap(await api.GET("/documents", { params: { query: filters } })),
    placeholderData: keepPreviousData,
    // Live status: poll only while something on screen is still being processed.
    refetchInterval: (query) => (query.state.data?.items.some((d) => isBusy(d.status)) ? POLL_MS : false),
  });
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: documentKeys.detail(id),
    queryFn: async () =>
      unwrap(await api.GET("/documents/{document_id}", { params: { path: { document_id: id } } })),
    refetchInterval: (query) => (query.state.data && isBusy(query.state.data.status) ? POLL_MS : false),
    retry: false,
  });
}

export function useChunks(id: string, offset: number, enabled: boolean) {
  return useQuery({
    queryKey: documentKeys.chunks(id, offset),
    queryFn: async () =>
      unwrap(
        await api.GET("/documents/{document_id}/chunks", {
          params: { path: { document_id: id }, query: { offset, limit: 10 } },
        }),
      ),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) =>
      unwrap(
        await api.POST("/documents", {
          // The generated type models the multipart field as a string; we send the File itself.
          body: { file: file as unknown as string },
          bodySerializer: (body) => {
            const form = new FormData();
            form.append("file", body.file as unknown as Blob);
            return form;
          },
        }),
        "Upload failed",
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: documentKeys.all }),
  });
}

export function useReprocessDocument(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/documents/{document_id}/reprocess", { params: { path: { document_id: id } } }),
        "Reprocess failed",
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: documentKeys.all }),
  });
}

/** Every chunk of a document, in order (the API pages at 100). Used by the viewer. */
export function useAllChunks(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["documents", "all-chunks", id] as const,
    queryFn: async () => {
      const items: Chunk[] = [];
      for (let offset = 0; ; offset += 100) {
        const page = unwrap(
          await api.GET("/documents/{document_id}/chunks", {
            params: { path: { document_id: id }, query: { offset, limit: 100 } },
          }),
        );
        items.push(...page.items);
        if (items.length >= page.total || page.items.length === 0) return items;
      }
    },
    enabled,
  });
}
