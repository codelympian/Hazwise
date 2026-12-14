"use client";

import { type ChangeEvent, type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useChangePassword, useSession } from "@/lib/session";
import { MIN_PASSWORD } from "@/lib/team";

const EMPTY = { current: "", next: "", confirm: "" };

/** Every user changes their own password here; other devices are signed out (ADR-073). */
export function ChangePasswordCard() {
  const session = useSession();
  const change = useChangePassword();
  const [form, setForm] = useState(EMPTY);
  const [mismatch, setMismatch] = useState(false);

  function update(field: keyof typeof EMPTY) {
    return (event: ChangeEvent<HTMLInputElement>) => {
      setForm((current) => ({ ...current, [field]: event.target.value }));
      if (field !== "current") setMismatch(false);
    };
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (form.next !== form.confirm) {
      setMismatch(true);
      return;
    }
    change.mutate(
      { current_password: form.current, new_password: form.next },
      {
        onSuccess: () => {
          setForm(EMPTY);
          toast.success("Password changed. Any other device signed in to your account has been signed out.");
        },
      },
    );
  }

  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle className="text-base">
          <h2>Change password</h2>
        </CardTitle>
        <CardDescription>
          If an admin gave you a temporary password, replace it with your own. Changing it signs you out on every other
          device.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          {change.error && (
            <Alert variant="destructive">
              <AlertDescription>{change.error.message}</AlertDescription>
            </Alert>
          )}
          {/* Tells password managers whose password this is, so they update the right entry. */}
          <input type="text" name="username" autoComplete="username" value={session.data?.user.email ?? ""} readOnly hidden />
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="flex flex-col gap-2">
              <Label htmlFor="current-password">Current password</Label>
              <Input
                id="current-password"
                type="password"
                required
                maxLength={128}
                autoComplete="current-password"
                value={form.current}
                onChange={update("current")}
              />
            </div>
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
          </div>
          <div>
            <Button type="submit" disabled={change.isPending}>
              {change.isPending ? "Changing…" : "Change password"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
