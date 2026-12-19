"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { API_URL, api, type components, errorMessage, getCsrfToken, unwrap } from "@/lib/api/client";

export type Conversation = components["schemas"]["ConversationOut"];
export type ConversationDetail = components["schemas"]["ConversationDetailOut"];
export type Message = components["schemas"]["MessageOut"];
export type Citation = components["schemas"]["CitationOut"];
export type Source = components["schemas"]["SourceOut"];

/** Payload of the first SSE event (the backend's StreamStartOut). */
export type StreamStart = { user_message_id: string; search_query: string; sources: Source[] };

export const assistantKeys = {
  all: ["assistant"] as const,
  list: ["assistant", "conversations"] as const,
  detail: (id: string) => ["assistant", "conversation", id] as const,
  sources: (conversationId: string, messageId: string) =>
    ["assistant", "sources", conversationId, messageId] as const,
};

export const SUGGESTED_QUESTIONS = [
  "What went wrong in our hot work incidents, and what controls were added afterwards?",
  "Who is allowed to remove a lockout/tagout lock?",
  "What are the gas testing requirements before confined space entry?",
  "Which incidents involved SIMOPS, and what were the root causes?",
];

export function useConversations() {
  return useQuery({
    queryKey: assistantKeys.list,
    queryFn: async () => unwrap(await api.GET("/conversations")),
  });
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: assistantKeys.detail(id ?? ""),
    queryFn: async () =>
      unwrap(
        await api.GET("/conversations/{conversation_id}", {
          params: { path: { conversation_id: id ?? "" } },
        }),
      ),
    enabled: Boolean(id),
    retry: false,
  });
}

export function useMessageSources(conversationId: string | null, messageId: string | null) {
  return useQuery({
    queryKey: assistantKeys.sources(conversationId ?? "", messageId ?? ""),
    queryFn: async () =>
      unwrap(
        await api.GET("/conversations/{conversation_id}/messages/{message_id}/sources", {
          params: { path: { conversation_id: conversationId ?? "", message_id: messageId ?? "" } },
        }),
      ),
    enabled: Boolean(conversationId && messageId),
    staleTime: Infinity, // what the model saw for a stored answer never changes
  });
}

export function useCreateConversation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/conversations", { body: {} })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: assistantKeys.list }),
  });
}

export function useDeleteConversation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      const result = await api.DELETE("/conversations/{conversation_id}", {
        params: { path: { conversation_id: id } },
      });
      if (!result.response.ok) throw new Error(errorMessage(result.error, "Delete failed"));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: assistantKeys.list }),
  });
}

export function useFeedback(conversationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ messageId, rating }: { messageId: string; rating: "up" | "down" }) => {
      const result = await api.PUT("/messages/{message_id}/feedback", {
        params: { path: { message_id: messageId } },
        body: { rating },
      });
      if (!result.response.ok) throw new Error(errorMessage(result.error, "Couldn't save feedback"));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: assistantKeys.detail(conversationId) }),
  });
}

// ------------------------------------------------------------------ SSE streaming

export type SseEvent = { event: string; data: string };

/**
 * Split buffered SSE text into complete events. Returns the events and the
 * unfinished tail, which the caller keeps for the next network chunk.
 */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SseEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

export type StreamHandlers = {
  onSources: (start: StreamStart) => void;
  onDelta: (text: string) => void;
  onDone: (message: Message) => void;
  onError: (detail: string) => void;
};

/** POST a question and dispatch the server-sent events as they arrive. */
export async function streamMessage(
  conversationId: string,
  content: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const csrf = getCsrfToken();
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const response = await fetch(`${API_URL}/conversations/${conversationId}/messages`, {
    method: "POST",
    credentials: "include",
    headers,
    body: JSON.stringify({ content }),
    signal,
  });
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    handlers.onError(errorMessage(body, `The request failed (${response.status}).`));
    return;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let finished = false;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    const parsed = parseSse(buffer + value);
    buffer = parsed.rest;
    for (const { event, data } of parsed.events) {
      const payload = JSON.parse(data);
      if (event === "sources") handlers.onSources(payload as StreamStart);
      else if (event === "delta") handlers.onDelta((payload as { text: string }).text);
      else if (event === "done") {
        finished = true;
        handlers.onDone(payload as Message);
      } else if (event === "error") {
        finished = true;
        handlers.onError((payload as { detail: string }).detail);
      }
    }
  }
  if (!finished) handlers.onError("The answer stream ended unexpectedly. Please try again.");
}

// ------------------------------------------------------------------ display helpers

export const FLAG_LABELS: Record<string, string> = {
  invalid_citation_removed: "A citation that didn't match a retrieved passage was removed.",
  uncited_claim_removed: "A statement without a valid citation was removed.",
  downgraded_no_valid_citations: "No statement had a valid citation, so no answer is given.",
  format_not_followed: "The model didn't use the expected answer format.",
  truncated: "The answer hit the length limit and may be incomplete.",
  refusal_fallback_used: "The primary model declined; a fallback model answered.",
  rewrite_failed: "The follow-up couldn't be rewritten; it was searched together with your previous question.",
};

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** The plain line under every answer, for everyone (ADR-090): how much the assistant
 * searched. Users otherwise can't tell it sees a few excerpts, not whole documents. */
export function excerptLine(
  message: Pick<Message, "answer_status" | "excerpt_count" | "document_count">,
): string {
  const { answer_status: status, excerpt_count: excerpts, document_count: documents } = message;
  if (excerpts === null || excerpts === undefined || (status !== "answered" && status !== "insufficient_evidence")) {
    return "";
  }
  if (excerpts === 0) return "No excerpts from your documents matched this question.";
  const from = documents === null || documents === undefined ? "" : ` from ${plural(documents, "document")}`;
  const line = `Based on ${plural(excerpts, "excerpt")}${from}.`;
  return status === "insufficient_evidence" ? `${line} The documents may say more than these excerpts.` : line;
}

/** Hide the model's INSUFFICIENT_EVIDENCE marker line while the answer streams. */
export function streamingDisplayText(raw: string): { text: string; insufficient: boolean } {
  const trimmed = raw.trimStart();
  const match = /^\W*INSUFFICIENT_EVIDENCE\W*(\n|$)/.exec(trimmed);
  if (match) return { text: trimmed.slice(match[0].length), insufficient: true };
  // Don't flash a half-written marker either.
  if ("INSUFFICIENT_EVIDENCE".startsWith(trimmed.replace(/\W/g, "")) && trimmed.length < 25) {
    return { text: "", insufficient: false };
  }
  return { text: raw, insufficient: false };
}

export function formatPages(start: number | null, end: number | null): string | null {
  if (start === null) return null;
  return end === null || end === start ? `p. ${start}` : `pp. ${start}–${end}`;
}

/** In-app document viewer, opened at the cited passage. */
export function viewerHref(documentId: string, chunkId: string, page: number | null): string {
  const params = new URLSearchParams({ chunk: chunkId });
  if (page !== null) params.set("page", String(page));
  return `/documents/${documentId}/view?${params.toString()}`;
}

/** Smooth scrolling only for users who haven't asked for reduced motion. */
export function scrollBehavior(): ScrollBehavior {
  if (typeof window === "undefined" || !window.matchMedia) return "auto";
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}
