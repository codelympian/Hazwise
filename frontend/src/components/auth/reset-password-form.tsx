"use client";

import Link from "next/link";
import { type ChangeEvent, type FormEvent, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api/client";
import { tokenFromHash, useResetPassword } from "@/lib/password-reset";
import { MIN_PASSWORD } from "@/lib/team";

const LINK = "font-medium text-foreground underline underline-offset-4";
const EMPTY = { next: "", confirm: "" };

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

/**
 * The token sits in the link's fragment (#token=…), which browsers never send to a
 * server, so it stays out of logs and Referer headers. The server render can't see
 * it: `undefined` until the browser has read it, then the token or null.
 */
function useResetToken(): string | null | undefined {
  return useSyncExternalStore(
    subscribe,
    () => tokenFromHash(window.location.hash),
    () => undefined,
  );
}

/** Choose a new password from an emailed reset link (ADR-091). */
export function ResetPasswordForm() {
  const token = useResetToken();
  const reset = useResetPassword();
  const [form, setForm] = useState(EMPTY);
  const [mismatch, setMismatch] = useState(false);
  const doneHeading = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (reset.isSuccess) doneHeading.current?.focus();
  }, [reset.isSuccess]);

  function update(field: keyof typeof EMPTY) {
    return (event: ChangeEvent<HTMLInputElement>) => {
      setForm((current) => ({ ...current, [field]: event.target.value }));
      setMismatch(false);
    };
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) return;
    if (form.next !== form.confirm) {
      setMismatch(true);
      return;
    }
    reset.mutate({ token, new_password: form.next });
  }

  if (token === undefined) return null; // only during the server render and hydration

  if (reset.isSuccess) {
    return (
      <Card>
        <CardHeader>
          <CardTitle ref={doneHeading} tabIndex={-1} className="outline-none">
            Password reset
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4 text-sm">
          <p role="status">
            Your password has been changed, and every device signed in to your account has been signed out.
          </p>
          <Button asChild>
            <Link href="/login">Sign in with your new password</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (token === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>This reset link is incomplete</CardTitle>
          <CardDescription>
            Open the link from your email again, making sure you copy all of it, or ask for a new one.
          </CardDescription>
        </CardHeader>
        <CardContent className="text-sm">
          <Link href="/forgot-password" className={LINK}>
            Ask for a new link
          </Link>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Choose a new password</CardTitle>
        <CardDescription>This signs you out on every device. Then sign in with the new password.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          {reset.error && (
            <Alert variant="destructive">
              <AlertDescription>
                {reset.error.message}{" "}
                {reset.error instanceof ApiError && reset.error.status === 400 && (
                  <Link href="/forgot-password" className={LINK}>
                    Ask for a new link
                  </Link>
                )}
              </AlertDescription>
            </Alert>
          )}
          <div className="flex flex-col gap-2">
            <Label htmlFor="new-password">New password</Label>
            <Input
              id="new-password"
              type="password"
              required
              minLength={MIN_PASSWORD}
              maxLength={128}
              autoComplete="new-password"
              aria-describedby="new-password-hint"
              value={form.next}
              onChange={update("next")}
            />
            <p id="new-password-hint" className="text-xs text-muted-foreground">
              At least {MIN_PASSWORD} characters.
            </p>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="confirm-password">Confirm new password</Label>
            <Input
              id="confirm-password"
              type="password"
              required
              maxLength={128}
              autoComplete="new-password"
              aria-invalid={mismatch || undefined}
              aria-describedby={mismatch ? "confirm-password-error" : undefined}
              value={form.confirm}
              onChange={update("confirm")}
            />
            {mismatch && (
              <p id="confirm-password-error" className="text-xs text-destructive">
                The new passwords don&apos;t match.
              </p>
            )}
          </div>
          <Button type="submit" disabled={reset.isPending}>
            {reset.isPending ? "Resetting…" : "Reset password"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
