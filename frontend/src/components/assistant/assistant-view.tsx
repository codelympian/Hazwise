"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Loader2, Search } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import {
  assistantKeys,
  type Message,
  type Source,
  scrollBehavior,
  streamingDisplayText,
  streamMessage,
  SUGGESTED_QUESTIONS,
  useConversation,
  useCreateConversation,
  useFeedback,
  useMessageSources,
} from "@/lib/assistant";

import { AnswerMarkdown } from "./answer-markdown";
import { AssistantMessage } from "./assistant-message";
import { Composer } from "./composer";
import { ConversationList } from "./conversation-list";
import { EvidencePanel } from "./evidence-panel";

const ANNOUNCEMENTS: Record<NonNullable<Message["answer_status"]>, string> = {
  answered: "Answer ready.",
  insufficient_evidence: "Insufficient evidence to answer.",
  error: "The answer failed.",
};

/** The answer currently streaming in (not yet saved/validated). */
type Pending = {
  conversationId: string;
  question: string;
  sources: Source[] | null;
  text: string;
};

function UserBubble({ text }: { text: string }) {
  return (
    <div className="ml-auto max-w-[85%] rounded-xl bg-primary px-4 py-2.5 text-sm whitespace-pre-wrap text-primary-foreground">
      {text}
    </div>
  );
}

function StreamingAnswer({ pending }: { pending: Pending }) {
  const { text, insufficient } = streamingDisplayText(pending.text);
  return (
    <article aria-label="Answer in progress" aria-busy="true" className="flex flex-col gap-2 rounded-xl border bg-card p-4">
      <p className="flex items-center gap-2 text-xs text-muted-foreground">
        {pending.sources === null ? (
          <>
            <Search className="size-3.5" aria-hidden /> Searching your documents…
          </>
        ) : (
          <>
            <Loader2 className="size-3.5 motion-safe:animate-spin" aria-hidden />
            {insufficient ? "Checking the evidence…" : `Writing an answer from ${pending.sources.length} excerpts…`}
          </>
        )}
      </p>
      {text && <AnswerMarkdown text={text} validRefs={new Set()} />}
      <p className="text-xs text-muted-foreground">Citations are checked when the answer is complete.</p>
    </article>
  );
}

function EmptyConversation({ onPick, disabled }: { onPick: (q: string) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col gap-4 py-6">
      <div>
        <h2 className="text-base font-semibold">Ask about your safety documents</h2>
        <p className="mt-1 max-w-xl text-sm text-muted-foreground">
          Answers are built only from your organisation&apos;s documents, cite the exact passages they rely on,
          and say plainly when the evidence is insufficient. The assistant is advisory: decisions stay with
          competent people.
        </p>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {SUGGESTED_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            disabled={disabled}
            onClick={() => onPick(q)}
            className="rounded-lg border bg-card p-3 text-left text-sm transition-colors hover:border-primary/50 hover:bg-accent disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

export function AssistantView() {
  const router = useRouter();
  const params = useSearchParams();
  const conversationId = params.get("c");
  const queryClient = useQueryClient();
  const conversation = useConversation(conversationId);
  const create = useCreateConversation();
  const feedback = useFeedback(conversationId ?? "");

  const [pending, setPending] = useState<Pending | null>(null);
  const [announcement, setAnnouncement] = useState("");
  // The selected answer/source belongs to one conversation; switching resets it.
  const [selection, setSelection] = useState<{
    conversationId: string | null;
    messageId: string | null;
    ref: string | null;
  }>({ conversationId: null, messageId: null, ref: null });
  const selected =
    selection.conversationId === conversationId ? selection : { messageId: null, ref: null };
  const setSelected = (next: { messageId: string | null; ref: string | null }) =>
    setSelection({ conversationId, ...next });
  const abortRef = useRef<AbortController | null>(null);
  const threadEndRef = useRef<HTMLDivElement>(null);

  const messages = conversation.data?.messages ?? [];
  const lastAnswer = [...messages].reverse().find((m) => m.role === "assistant") ?? null;
  const panelMessageId = selected.messageId ?? lastAnswer?.id ?? null;
  const streamingHere = pending !== null && pending.conversationId === conversationId;
  const storedSources = useMessageSources(conversationId, streamingHere ? null : panelMessageId);

  const streamConversationRef = useRef<string | null>(null);

  // Switching to another conversation stops a stream that belongs to a different one.
  // (Starting a new conversation changes the URL mid-stream; that stream must survive.)
  useEffect(() => {
    if (abortRef.current && streamConversationRef.current !== conversationId) {
      abortRef.current.abort(); // its catch handler clears the pending answer
      abortRef.current = null;
    }
  }, [conversationId]);

  // Leaving the page stops any stream.
  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    threadEndRef.current?.scrollIntoView?.({ block: "end", behavior: scrollBehavior() });
  }, [messages.length, pending?.text, pending?.sources]);

  async function send(question: string) {
    if (pending) return;
    let target = conversationId;
    try {
      if (!target) {
        target = (await create.mutateAsync()).id;
        router.replace(`/assistant?c=${target}`);
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Couldn't start a conversation");
      return;
    }
    const id = target;
    const controller = new AbortController();
    abortRef.current = controller;
    streamConversationRef.current = id;
    setPending({ conversationId: id, question, sources: null, text: "" });
    setSelected({ messageId: null, ref: null });

    let sources: Source[] = [];
    const finish = async (answer: Message | null) => {
      setAnnouncement(answer ? ANNOUNCEMENTS[answer.answer_status ?? "answered"] : "The answer failed.");
      if (answer) {
        // Seed the evidence panel's cache with what the stream already sent.
        const cited = new Set(answer.citations.map((c) => c.chunk_id));
        queryClient.setQueryData(
          assistantKeys.sources(id, answer.id),
          sources.map((s) => ({ ...s, cited: cited.has(s.chunk_id) })),
        );
        setSelection({ conversationId: id, messageId: answer.id, ref: null });
      }
      await Promise.all([
        queryClient.refetchQueries({ queryKey: assistantKeys.detail(id) }),
        queryClient.invalidateQueries({ queryKey: assistantKeys.list }),
      ]);
      abortRef.current = null;
      streamConversationRef.current = null;
      setPending(null);
    };

    try {
      await streamMessage(
        id,
        question,
        {
          onSources: (start) => {
            sources = start.sources;
            setPending((p) => (p ? { ...p, sources: start.sources } : p));
          },
          onDelta: (text) => setPending((p) => (p ? { ...p, text: p.text + text } : p)),
          onDone: (answer) => void finish(answer),
          onError: (detail) => {
            toast.error(detail);
            void finish(null);
          },
        },
        controller.signal,
      );
    } catch (e) {
      if (!controller.signal.aborted) toast.error(e instanceof Error ? e.message : "The request failed");
      setPending(null);
    }
  }

  function cite(messageId: string, ref: string) {
    setSelected({ messageId, ref });
  }

  const notFound = conversation.error instanceof ApiError && conversation.error.status === 404;
  const panelSources = streamingHere ? (pending.sources ?? undefined) : storedSources.data;

  return (
    // minmax(0,1fr) on small screens too: an implicit `auto` column grows to the widest
    // unwrapped item (a long conversation title) and the page scrolls sideways at 320 px.
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[14rem_minmax(0,1fr)] xl:grid-cols-[14rem_minmax(0,1fr)_22rem]">
      <div className="lg:sticky lg:top-6 lg:max-h-[calc(100dvh-8rem)] lg:self-start lg:overflow-y-auto">
        <ConversationList
          activeId={conversationId}
          onNew={() => router.push("/assistant")}
          onDeleted={(id) => id === conversationId && router.replace("/assistant")}
        />
      </div>

      <section aria-labelledby="conversation-heading" className="flex min-w-0 flex-col gap-4">
        <h2 id="conversation-heading" className="sr-only">
          Conversation
        </h2>
        {/* Screen readers hear status changes, not every streamed word. */}
        <p role="status" aria-live="polite" className="sr-only">
          {streamingHere
            ? pending.sources === null
              ? "Searching your documents."
              : "Writing an answer."
            : announcement}
        </p>
        {conversationId && conversation.isPending && !streamingHere && (
          <div role="status" className="flex flex-col gap-3" aria-busy="true" aria-label="Loading conversation">
            <Skeleton className="ml-auto h-10 w-2/3" />
            <Skeleton className="h-40 w-full" />
          </div>
        )}
        {notFound && (
          <p className="text-sm text-muted-foreground">
            This conversation doesn&apos;t exist, or it isn&apos;t yours. Start a new one below.
          </p>
        )}
        {!conversationId || (conversation.data && messages.length === 0 && !streamingHere) ? (
          <EmptyConversation onPick={send} disabled={pending !== null} />
        ) : null}

        {messages.map((m) =>
          m.role === "user" ? (
            <UserBubble key={m.id} text={m.content} />
          ) : (
            <AssistantMessage
              key={m.id}
              message={m}
              isActive={m.id === panelMessageId && !streamingHere}
              activeRef={selected.messageId === m.id || (!selected.messageId && m.id === panelMessageId) ? selected.ref : null}
              onCite={(ref) => cite(m.id, ref)}
              onFeedback={(rating) =>
                feedback.mutate({ messageId: m.id, rating }, { onError: (e) => toast.error(e.message) })
              }
              feedbackPending={feedback.isPending}
            />
          ),
        )}
        {streamingHere && (
          <>
            <UserBubble text={pending.question} />
            <StreamingAnswer pending={pending} />
          </>
        )}
        <div ref={threadEndRef} />
        <div className="sticky bottom-0 bg-background pt-2 pb-1">
          <Composer disabled={pending !== null} onSend={send} />
        </div>
      </section>

      {/* Between lg and xl the Evidence panel sits under the conversation, in the same
          column. Spanning both columns put it under the sticky conversation list, which
          stays pinned within the whole grid and was drawn over the panel. */}
      <aside
        aria-label="Evidence"
        className="flex flex-col gap-3 lg:col-start-2 xl:col-start-auto xl:sticky xl:top-6 xl:col-span-1 xl:max-h-[calc(100dvh-8rem)] xl:self-start xl:overflow-y-auto"
      >
        <h2 className="text-sm font-semibold">Evidence</h2>
        <EvidencePanel
          sources={panelSources}
          loading={!streamingHere && Boolean(panelMessageId) && storedSources.isPending}
          activeRef={selected.ref}
          onSelect={(ref) => setSelected({ messageId: selected.messageId ?? panelMessageId, ref })}
          streaming={streamingHere}
        />
      </aside>
    </div>
  );
}
