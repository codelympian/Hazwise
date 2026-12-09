"use client";

import { MessageSquarePlus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { type Conversation, useConversations, useDeleteConversation } from "@/lib/assistant";
import { cn } from "@/lib/utils";

const dateFormat = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });

type Props = { activeId: string | null; onNew: () => void; onDeleted: (id: string) => void };

export function ConversationList({ activeId, onNew, onDeleted }: Props) {
  const { data, isPending, isError, error, refetch } = useConversations();
  const remove = useDeleteConversation();
  const [confirming, setConfirming] = useState<Conversation | null>(null);

  function confirmDelete() {
    if (!confirming) return;
    const id = confirming.id;
    remove.mutate(id, {
      onSuccess: () => {
        toast.success("Conversation deleted.");
        onDeleted(id);
      },
      onError: (e) => toast.error(e.message),
      onSettled: () => setConfirming(null),
    });
  }

  return (
    <nav aria-label="Conversations" className="flex flex-col gap-3">
      <Button variant="outline" size="sm" className="justify-start" onClick={onNew}>
        <MessageSquarePlus aria-hidden /> New conversation
      </Button>
      {isPending && (
        <div role="status" className="flex flex-col gap-1.5" aria-busy="true" aria-label="Loading conversations">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      )}
      {isError && <LoadError what="your conversations" error={error} onRetry={() => void refetch()} />}
      {data && data.length === 0 && (
        <p className="px-1 text-xs text-muted-foreground">No conversations yet. Ask a question to start one.</p>
      )}
      {data && data.length > 0 && (
        <ul className="flex flex-col gap-0.5">
          {data.map((c) => (
            <li key={c.id} className="group relative">
              <Link
                href={`/assistant?c=${c.id}`}
                aria-current={c.id === activeId ? "page" : undefined}
                className={cn(
                  "flex flex-col rounded-md px-2 py-1.5 pr-8 text-sm hover:bg-accent",
                  c.id === activeId && "bg-accent font-medium",
                )}
              >
                <span className="truncate">{c.title}</span>
                <span className="text-xs font-normal text-muted-foreground">
                  {dateFormat.format(new Date(c.updated_at))}
                </span>
              </Link>
              <Button
                variant="ghost"
                size="icon-xs"
                className="absolute top-1.5 right-1 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
                aria-label={`Delete conversation: ${c.title}`}
                onClick={() => setConfirming(c)}
              >
                <Trash2 aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Dialog open={confirming !== null} onOpenChange={(open) => !open && setConfirming(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this conversation?</DialogTitle>
            <DialogDescription>
              &ldquo;{confirming?.title}&rdquo; and all its answers and feedback will be permanently deleted.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
            <Button variant="destructive" onClick={confirmDelete} disabled={remove.isPending}>
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </nav>
  );
}
