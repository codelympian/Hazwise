"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";

/**
 * The one way a page says a request failed: what failed, and a Retry. A 404
 * gets a way back instead, since asking again won't make the thing exist.
 * role="alert" so a screen reader hears it when it replaces a loading state.
 */
export function LoadError({
  what,
  error,
  onRetry,
  notFound,
}: {
  what: string;
  error: unknown;
  onRetry: () => void;
  notFound?: { text: string; back: string; backLabel: string };
}) {
  if (notFound && error instanceof ApiError && error.status === 404) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 rounded-md border px-4 py-3 text-sm">
        <span>{notFound.text}</span>
        <Link href={notFound.back} className="inline-flex items-center gap-1 font-medium hover:underline">
          <ArrowLeft className="size-3.5" aria-hidden />
          {notFound.backLabel}
        </Link>
      </div>
    );
  }
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-destructive/30 px-4 py-3 text-sm text-destructive"
    >
      <span>Couldn&apos;t load {what}.</span>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}
