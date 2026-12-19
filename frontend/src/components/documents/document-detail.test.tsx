import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DocumentDetail } from "./document-detail";

const state = vi.hoisted(() => ({ technical: false, canReprocess: false }));
const useChunks = vi.hoisted(() => vi.fn());

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/lib/session", () => ({ useTechnicalDetails: () => state.technical }));
vi.mock("@/lib/documents", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/documents")>()),
  useDocument: () => ({
    isPending: false,
    error: null,
    refetch: vi.fn(),
    data: {
      id: "d1",
      filename: "vol4.pdf",
      title: "Volume 4",
      file_type: "pdf",
      doc_type: "incident_report",
      status: "ready",
      error: null,
      size_bytes: 1000,
      page_count: 31,
      chunk_count: state.technical ? 43 : null,
      site: null,
      incident_date: null,
      category: null,
      severity: null,
      is_synthetic: false,
      created_at: "2026-12-18T10:00:00Z",
      processed_at: "2026-12-18T10:01:00Z",
      metadata: { title: { value: "Volume 4", provenance: "extracted", evidence: "VOLUME: 4" } },
      extraction_note: null,
      can_reprocess: state.canReprocess,
    },
  }),
  useChunks: (...args: unknown[]) => useChunks(...args),
  useReprocessDocument: () => ({ mutate: vi.fn(), isPending: false }),
}));

const CHUNKS = {
  isPending: false,
  isError: false,
  data: {
    total: 1,
    items: [{ id: "c1", chunk_index: 0, header: "VOLUME: 4", body: "Incident reports", section_path: "", page_start: 1, page_end: 5, token_count: 124 }],
  },
};

beforeEach(() => {
  state.technical = false;
  state.canReprocess = false;
  useChunks.mockReset().mockReturnValue(CHUNKS);
});

describe("DocumentDetail (ADR-090)", () => {
  it("shows the metadata in plain words but no chunks without technical details", () => {
    render(<DocumentDetail id="d1" />);
    expect(screen.getByText("From document")).toBeInTheDocument();
    expect(screen.queryByText("Chunks")).toBeNull();
    expect(screen.queryByText(/124 tokens/)).toBeNull();
    expect(useChunks).toHaveBeenCalledWith("d1", 0, false); // never asked for
  });

  it("shows the chunk list with token counts when technical details are on", () => {
    state.technical = true;
    render(<DocumentDetail id="d1" />);
    expect(screen.getByText("Chunks")).toBeInTheDocument();
    expect(screen.getByText(/124 tokens/)).toBeInTheDocument();
  });

  it("offers Reprocess only to those allowed (admins and the uploader)", () => {
    const { unmount } = render(<DocumentDetail id="d1" />);
    expect(screen.queryByRole("button", { name: /Reprocess/ })).toBeNull();
    unmount();

    state.canReprocess = true;
    render(<DocumentDetail id="d1" />);
    expect(screen.getByRole("button", { name: /Reprocess/ })).toBeInTheDocument();
  });
});
