import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { findTarget, withPageBreaks } from "@/components/documents/document-viewer";
import type { Message, Source } from "@/lib/assistant";
import type { Chunk } from "@/lib/documents";

import { AnswerMarkdown } from "./answer-markdown";
import { AssistantMessage, splitSections } from "./assistant-message";
import { EvidencePanel } from "./evidence-panel";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: "m1",
    role: "assistant",
    content:
      "## From your documents\n- Gas tests are repeated every two hours [S1].\n\n## Analysis\nPermits need a re-test field.",
    answer_status: "answered",
    citations: [
      {
        ref: "S1",
        chunk_id: "c1",
        document_id: "d1",
        document_title: "Hot Work Procedure",
        filename: "sp-01.pdf",
        doc_type: "procedure",
        section: "Gas testing",
        page_start: 2,
        page_end: 2,
      },
    ],
    flags: [],
    search_query: "gas testing",
    provider: "mock",
    model: "mock",
    input_tokens: 900,
    output_tokens: 100,
    cost_usd: 0,
    latency_ms: 1200,
    created_at: "2026-12-05T10:00:00Z",
    feedback: null,
    excerpt_count: 8,
    document_count: 2,
    ...overrides,
  };
}

function source(ref: string, cited: boolean, overrides: Partial<Source> = {}): Source {
  return {
    ref,
    chunk_id: `chunk-${ref}`,
    document_id: "d1",
    document_title: `Doc ${ref}`,
    filename: "f.pdf",
    doc_type: "incident_report",
    section: "Summary",
    page_start: 4,
    page_end: 5,
    body: `Passage text for ${ref}`,
    cited,
    available: true,
    ...overrides,
  };
}

describe("AnswerMarkdown (sanitised model output)", () => {
  it("never renders raw HTML or javascript: links from the model", () => {
    const { container } = render(
      <AnswerMarkdown text={'Hi <img src=x onerror="alert(1)"> <script>alert(2)</script> [click](javascript:alert(3))'} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    const link = screen.getByText("click").closest("a");
    expect(link?.getAttribute("href") ?? "").not.toContain("javascript");
  });

  it("turns only validated refs into clickable citation chips", async () => {
    const onCite = vi.fn();
    render(<AnswerMarkdown text="Fact [S1]. Other [S7]." validRefs={new Set(["S1"])} onCite={onCite} />);
    await userEvent.click(screen.getByRole("button", { name: "Show source S1" }));
    expect(onCite).toHaveBeenCalledWith("S1");
    expect(screen.queryByRole("button", { name: "Show source S7" })).toBeNull();
  });

  it("doesn't turn a hand-written #cite- link into a chip for an unvalidated ref", () => {
    render(<AnswerMarkdown text="Fact [S1]. Sneaky [look](#cite-S9)." validRefs={new Set(["S1"])} />);
    expect(screen.getByRole("button", { name: "Show source S1" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show source S9" })).toBeNull();
    expect(screen.getByText(/look/)).toBeInTheDocument();
  });
});

describe("AssistantMessage", () => {
  it("separates cited facts from analysis and labels controls as not approved", () => {
    render(<AssistantMessage message={message()} activeRef={null} isActive onCite={() => {}} />);
    const facts = screen.getByRole("region", { name: "From your documents" });
    expect(within(facts).getByText(/every two hours/)).toBeInTheDocument();
    const analysis = screen.getByRole("region", { name: "Analysis" });
    expect(within(analysis).getByText(/proposed, not approved/)).toBeInTheDocument();
    expect(within(analysis).getByText(/re-test field/)).toBeInTheDocument();
    expect(screen.getByText("Based on 8 excerpts from 2 documents.")).toBeInTheDocument();
  });

  it("shows insufficient evidence plainly, with what was removed", () => {
    render(
      <AssistantMessage
        message={message({
          answer_status: "insufficient_evidence",
          content: "The retrieved documents don't support a cited answer.",
          citations: [],
          flags: ["uncited_claim_removed", "downgraded_no_valid_citations"],
        })}
        activeRef={null}
        isActive
        onCite={() => {}}
      />,
    );
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(
      screen.getByText("Based on 8 excerpts from 2 documents. The documents may say more than these excerpts."),
    ).toBeInTheDocument();
    expect(screen.getByText(/statement without a valid citation was removed/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Analysis" })).toBeNull();
  });

  it("shows provider errors as an alert without feedback buttons", () => {
    render(
      <AssistantMessage
        message={message({ answer_status: "error", content: "Could not reach the provider.", citations: [] })}
        activeRef={null}
        isActive
        onCite={() => {}}
        onFeedback={() => {}}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Could not reach the provider.");
    expect(screen.queryByRole("button", { name: "Helpful" })).toBeNull();
    expect(screen.queryByText(/^Based on/)).toBeNull();
  });

  it("sends feedback", async () => {
    const onFeedback = vi.fn();
    render(<AssistantMessage message={message()} activeRef={null} isActive onCite={() => {}} onFeedback={onFeedback} />);
    await userEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    expect(onFeedback).toHaveBeenCalledWith("down");
  });

  it("shows what an answer used and cost only when the API sends it (technical details, ADR-090)", () => {
    const { unmount } = render(
      <AssistantMessage message={message()} activeRef={null} isActive onCite={() => {}} onFeedback={() => {}} />,
    );
    expect(screen.getByText("mock · 1000 tokens · $0 · 1.2 s")).toBeInTheDocument();
    unmount();

    const hidden = { model: null, input_tokens: null, output_tokens: null, cost_usd: null, latency_ms: null };
    render(
      <AssistantMessage message={message(hidden)} activeRef={null} isActive onCite={() => {}} onFeedback={() => {}} />,
    );
    expect(screen.queryByText(/tokens|cost unknown/)).toBeNull();
    expect(screen.getByRole("button", { name: "Helpful" })).toBeInTheDocument();
  });

  it("splitSections returns null when the headings are missing", () => {
    expect(splitSections("just text")).toBeNull();
    expect(splitSections("## From your documents\n- a [S1]")).toEqual({ documents: "- a [S1]", analysis: "" });
  });
});

describe("EvidencePanel", () => {
  it("lists cited passages first and links to the viewer at the cited page", () => {
    render(
      <EvidencePanel
        sources={[source("S1", false), source("S2", true)]}
        activeRef="S2"
        onSelect={() => {}}
      />,
    );
    const cited = screen.getByRole("region", { name: "Cited in the answer" });
    expect(within(cited).getByText("Doc S2")).toBeInTheDocument();
    expect(within(cited).getByText("Passage text for S2")).toBeInTheDocument(); // active = expanded
    const link = within(cited).getByRole("link", { name: /Open in document at pp. 4–5/ });
    expect(link).toHaveAttribute("href", "/documents/d1/view?chunk=chunk-S2&page=4");
    expect(screen.getByRole("region", { name: "Also retrieved, not cited" })).toHaveTextContent("Doc S1");
  });

  it("expands a passage on click and reports the selection", async () => {
    const onSelect = vi.fn();
    render(<EvidencePanel sources={[source("S1", true)]} activeRef={null} onSelect={onSelect} />);
    expect(screen.queryByText("Passage text for S1")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Doc S1/ }));
    expect(screen.getByText("Passage text for S1")).toBeInTheDocument();
    expect(onSelect).toHaveBeenCalledWith("S1");
  });

  it("says when a cited passage no longer exists", () => {
    render(
      <EvidencePanel sources={[source("S1", true, { available: false, body: "" })]} activeRef="S1" onSelect={() => {}} />,
    );
    expect(screen.getByText(/no longer available/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("document viewer targeting", () => {
  const chunk = (id: string, start: number | null, end: number | null): Chunk => ({
    id,
    chunk_index: 0,
    header: "h",
    body: "b",
    section_path: "s",
    page_start: start,
    page_end: end,
    token_count: 10,
  });
  const chunks = [chunk("a", 1, 1), chunk("b", 1, 2), chunk("c", 3, 3)];

  it("opens at the cited chunk, else the first chunk covering the page", () => {
    expect(findTarget(chunks, "c", 1)).toBe("c");
    expect(findTarget(chunks, "missing", 2)).toBe("b");
    expect(findTarget(chunks, null, 9)).toBeNull();
  });

  it("adds a page heading only when the page changes", () => {
    expect(withPageBreaks(chunks).map((c) => c.pageHeading)).toEqual(["Page 1", "Pages 1–2", "Page 3"]);
    expect(withPageBreaks([chunk("x", null, null), chunk("y", 2, 2), chunk("z", 2, 2)]).map((c) => c.pageHeading)).toEqual([
      null,
      "Page 2",
      null,
    ]);
  });
});
