import { afterEach, describe, expect, it, vi } from "vitest";

import { excerptLine, parseSse, streamingDisplayText, streamMessage, viewerHref } from "./assistant";

describe("parseSse", () => {
  it("returns complete events and keeps the unfinished tail", () => {
    const { events, rest } = parseSse('event: delta\ndata: {"text":"a"}\n\nevent: delta\ndata: {"te');
    expect(events).toEqual([{ event: "delta", data: '{"text":"a"}' }]);
    expect(rest).toBe('event: delta\ndata: {"te');
  });

  it("handles CRLF line endings and multi-line data", () => {
    const { events } = parseSse("event: done\r\ndata: line1\r\ndata: line2\r\n\r\n");
    expect(events).toEqual([{ event: "done", data: "line1\nline2" }]);
  });
});

describe("streamingDisplayText", () => {
  it("hides the insufficient-evidence marker line", () => {
    expect(streamingDisplayText("INSUFFICIENT_EVIDENCE\nNothing on cranes.")).toEqual({
      text: "Nothing on cranes.",
      insufficient: true,
    });
  });

  it("doesn't flash a half-streamed marker, but shows normal text", () => {
    expect(streamingDisplayText("INSUFFICIENT_EV").text).toBe("");
    expect(streamingDisplayText("## From your documents").text).toBe("## From your documents");
  });
});

it("builds a viewer link that opens at the cited chunk and page", () => {
  expect(viewerHref("doc-1", "chunk-9", 3)).toBe("/documents/doc-1/view?chunk=chunk-9&page=3");
  expect(viewerHref("doc-1", "chunk-9", null)).toBe("/documents/doc-1/view?chunk=chunk-9");
});

describe("streamMessage", () => {
  afterEach(() => vi.unstubAllGlobals());

  function sseResponse(chunks: string[], status = 200): Response {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    });
    return new Response(body, { status, headers: { "Content-Type": "text/event-stream" } });
  }

  function handlers() {
    return { onSources: vi.fn(), onDelta: vi.fn(), onDone: vi.fn(), onError: vi.fn() };
  }

  it("dispatches events even when a network chunk splits one in half", async () => {
    const stream = [
      'event: sources\ndata: {"user_message_id":"u1","search_query":"q","sources":[]}\n\nevent: del',
      'ta\ndata: {"text":"Hel"}\n\nevent: delta\ndata: {"text":"lo"}\n\n',
      'event: done\ndata: {"id":"m1","content":"Hello"}\n\n',
    ];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(stream)));
    const h = handlers();
    await streamMessage("c1", "question", h);
    expect(h.onSources).toHaveBeenCalledWith({ user_message_id: "u1", search_query: "q", sources: [] });
    expect(h.onDelta.mock.calls.map((call) => call[0])).toEqual(["Hel", "lo"]);
    expect(h.onDone).toHaveBeenCalledWith({ id: "m1", content: "Hello" });
    expect(h.onError).not.toHaveBeenCalled();
  });

  it("reports an API error body (e.g. 503 provider not configured)", async () => {
    const response = new Response(JSON.stringify({ detail: "LLM_MODEL_STRONG must be set" }), { status: 503 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    const h = handlers();
    await streamMessage("c1", "question", h);
    expect(h.onError).toHaveBeenCalledWith("LLM_MODEL_STRONG must be set");
  });

  it("treats a stream that ends without done as an error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(['event: delta\ndata: {"text":"Hi"}\n\n'])));
    const h = handlers();
    await streamMessage("c1", "question", h);
    expect(h.onError).toHaveBeenCalledWith(expect.stringContaining("ended unexpectedly"));
  });
});

describe("excerptLine", () => {
  const answered = { answer_status: "answered" as const, excerpt_count: 8, document_count: 2 };

  it("says how many excerpts from how many documents the answer was based on", () => {
    expect(excerptLine(answered)).toBe("Based on 8 excerpts from 2 documents.");
    expect(excerptLine({ ...answered, excerpt_count: 1, document_count: 1 })).toBe(
      "Based on 1 excerpt from 1 document.",
    );
  });

  it("adds that the documents may say more on an insufficient-evidence answer", () => {
    expect(excerptLine({ ...answered, answer_status: "insufficient_evidence" })).toBe(
      "Based on 8 excerpts from 2 documents. The documents may say more than these excerpts.",
    );
  });

  it("leaves the document count out when an older answer didn't record it", () => {
    expect(excerptLine({ ...answered, document_count: null })).toBe("Based on 8 excerpts.");
  });

  it("says so when no excerpt was found", () => {
    expect(excerptLine({ ...answered, answer_status: "insufficient_evidence", excerpt_count: 0, document_count: 0 })).toBe(
      "No excerpts from your documents matched this question.",
    );
  });

  it("is empty for errors and for messages without counts", () => {
    expect(excerptLine({ ...answered, answer_status: "error" })).toBe("");
    expect(excerptLine({ answer_status: null, excerpt_count: null, document_count: null })).toBe("");
  });
});
