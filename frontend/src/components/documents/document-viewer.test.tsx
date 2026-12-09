import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";

import { DocumentViewer } from "./document-viewer";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const state = vi.hoisted(() => ({
  doc: {} as Record<string, unknown>,
  chunks: {} as Record<string, unknown>,
}));

vi.mock("@/lib/documents", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/documents")>();
  return { ...actual, useDocument: () => state.doc, useAllChunks: () => state.chunks };
});

const DOC = {
  id: "d1",
  title: "Hot work procedure",
  filename: "hot-work.pdf",
  doc_type: "procedure",
  file_type: "pdf",
  status: "ready",
  is_synthetic: true,
};

beforeEach(() => {
  state.doc = { data: DOC, isPending: false, error: null, refetch: vi.fn() };
});

describe("DocumentViewer", () => {
  // Regression: a failed passage load used to render nothing, which looked like an empty document.
  it("says the passages failed to load, and retries", async () => {
    const refetch = vi.fn();
    state.chunks = { data: undefined, isPending: false, isError: true, error: new Error("boom"), refetch };
    const user = userEvent.setup();
    render(<DocumentViewer id="d1" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load the document's passages.");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("offers a way back when the document doesn't exist", () => {
    state.doc = { data: undefined, isPending: false, error: new ApiError(404, "Not found"), refetch: vi.fn() };
    state.chunks = { data: undefined, isPending: false, isError: false };
    render(<DocumentViewer id="missing" />);
    expect(screen.getByRole("alert")).toHaveTextContent("This document doesn't exist");
    expect(screen.getByRole("link", { name: "Back to documents" })).toHaveAttribute("href", "/documents");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });
});
