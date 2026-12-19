"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useRequestPasswordReset } from "@/lib/password-reset";

const LINK = "font-medium text-foreground underline underline-offset-4";

/** Ask for a password reset link by email (ADR-091). */
export function ForgotPasswordForm() {
  const request = useRequestPasswordReset();
  const [email, setEmail] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const sentHeading = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // The form is gone once the email is sent: move focus to what replaced it.
    if (sentTo) sentHeading.current?.focus();
  }, [sentTo]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    request.mutate(email, { onSuccess: () => setSentTo(email) });
  }

  if (sentTo) {
    return (
      <Card>
        <CardHeader>
          <CardTitle ref={sentHeading} tabIndex={-1} className="outline-none">
            Check your email
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4 text-sm">
          <p role="status">
            If an account exists for <span className="font-medium break-all">{sentTo}</span>, we&apos;ve
            sent it a link to reset the password. The link works once, for a limited time.
          </p>
          <p className="text-muted-foreground">
            Nothing after a few minutes? Check your spam folder, or{" "}
            <button
              type="button"
              className={`${LINK} cursor-pointer`}
              onClick={() => {
                request.reset();
                setSentTo(null);
              }}
            >
              ask again
            </button>
            .
          </p>
          <p className="text-center">
            <Link href="/login" className={LINK}>
              Back to sign in
            </Link>
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Forgot your password?</CardTitle>
        <CardDescription>Enter your account&apos;s email and we&apos;ll send you a link to choose a new one.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          {request.error && (
            <Alert variant="destructive">
              <AlertDescription>{request.error.message}</AlertDescription>
            </Alert>
          )}
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <Button type="submit" disabled={request.isPending}>
            {request.isPending ? "Sending…" : "Send reset link"}
          </Button>
          <p className="text-center text-sm text-muted-foreground">
            Remembered it?{" "}
            <Link href="/login" className={LINK}>
              Sign in
            </Link>
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
