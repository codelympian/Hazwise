"use client";

import { SendHorizontal } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useState } from "react";

import { Button } from "@/components/ui/button";

const MAX_CHARS = 2000;

type Props = { disabled: boolean; onSend: (question: string) => void };

export function Composer({ disabled, onSend }: Props) {
  const [value, setValue] = useState("");
  const question = value.trim();

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!question || disabled) return;
    onSend(question);
    setValue("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends; Shift+Enter adds a new line.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-1">
      <div className="flex items-end gap-2 rounded-xl border bg-card p-2 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/60">
        <label htmlFor="assistant-question" className="sr-only">
          Ask a question about your documents
        </label>
        <textarea
          id="assistant-question"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKeyDown}
          maxLength={MAX_CHARS}
          rows={2}
          placeholder="Ask about incidents, procedures or controls…"
          className="max-h-40 min-h-10 flex-1 resize-none bg-transparent px-1 py-1 text-sm outline-none placeholder:text-muted-foreground"
        />
        <Button type="submit" size="icon" disabled={disabled || !question} aria-label="Send question">
          <SendHorizontal aria-hidden />
        </Button>
      </div>
      <p className="flex justify-between px-1 text-xs text-muted-foreground">
        <span>Enter to send · Shift+Enter for a new line</span>
        {value.length > MAX_CHARS - 200 && (
          <span>
            {value.length}/{MAX_CHARS}
          </span>
        )}
      </p>
    </form>
  );
}
