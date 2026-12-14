"use client";

import { UserPlus } from "lucide-react";
import { type ChangeEvent, type FormEvent, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { LoadError } from "@/components/load-error";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useSession } from "@/lib/session";
import {
  canManageTeam,
  MIN_PASSWORD,
  type NewMember,
  ROLE_HELP,
  ROLE_LABELS,
  sortMembers,
  useAddMember,
  useTeam,
} from "@/lib/team";

// The same look as the other native selects (incident and rule forms): a native
// <select> is labelled by <label> and works with every screen reader.
const SELECT =
  "h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm dark:bg-input/30";

const EMPTY: NewMember = { full_name: "", email: "", password: "", role: "engineer" };

/** Admins see their organization's members and add new ones. Everyone else sees nothing. */
export function TeamPanel() {
  const session = useSession();
  const isAdmin = canManageTeam(session.data?.user.role);
  const team = useTeam(isAdmin);
  const [adding, setAdding] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);

  if (!isAdmin || !session.data) return null;
  const orgName = session.data.organization.name;
  const myId = session.data.user.id;

  function closeForm() {
    setAdding(false);
    // Return focus to the button that opened the form, so keyboard users aren't dropped at the top of the page.
    requestAnimationFrame(() => addButton.current?.focus());
  }

  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle className="text-base">
          <h2>Team</h2>
        </CardTitle>
        <CardDescription>
          The people in {orgName}. Add colleagues here and give them their sign-in details yourself: Hazwise sends no
          invite emails.
        </CardDescription>
        {!adding && (
          <CardAction>
            <Button ref={addButton} size="sm" onClick={() => setAdding(true)}>
              <UserPlus aria-hidden /> Add member
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {adding && <AddMemberForm onDone={closeForm} />}

        {team.isPending && (
          <Skeleton role="status" aria-busy="true" aria-label="Loading the team" className="h-32 w-full" />
        )}
        {team.isError && <LoadError what="the team" error={team.error} onRetry={() => void team.refetch()} />}
        {team.data && (
          <Table>
            <TableCaption className="sr-only">Members of {orgName}</TableCaption>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sortMembers(team.data).map((member) => (
                <TableRow key={member.id}>
                  <TableCell className="font-medium">
                    {member.full_name}
                    {member.id === myId && <span className="font-normal text-muted-foreground"> (you)</span>}
                  </TableCell>
                  <TableCell>{member.email}</TableCell>
                  <TableCell>
                    <Badge variant="secondary">{ROLE_LABELS[member.role]}</Badge>
                  </TableCell>
                  <TableCell className={member.is_active ? undefined : "text-muted-foreground"}>
                    {member.is_active ? "Active" : "Deactivated"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function AddMemberForm({ onDone }: { onDone: () => void }) {
  const add = useAddMember();
  const [form, setForm] = useState<NewMember>(EMPTY);
  const firstField = useRef<HTMLInputElement>(null);

  useEffect(() => firstField.current?.focus(), []);

  function update(field: keyof NewMember) {
    return (event: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      setForm((current) => ({ ...current, [field]: event.target.value }));
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    add.mutate(form, {
      onSuccess: (member) => {
        toast.success(
          `${member.full_name} added as ${ROLE_LABELS[member.role].toLowerCase()}. Give them their email and temporary password.`,
        );
        onDone();
      },
    });
  }

  return (
    <form onSubmit={onSubmit} aria-labelledby="add-member-heading" className="flex flex-col gap-4 rounded-lg border p-4">
      <h3 id="add-member-heading" className="text-sm font-medium">
        Add a member
      </h3>
      {add.error && (
        <Alert variant="destructive">
          <AlertDescription>{add.error.message}</AlertDescription>
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="member-name">Full name</Label>
          <Input
            id="member-name"
            ref={firstField}
            required
            maxLength={200}
            autoComplete="off"
            value={form.full_name}
            onChange={update("full_name")}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="member-email">Email</Label>
          <Input
            id="member-email"
            type="email"
            required
            maxLength={254}
            autoComplete="off"
            value={form.email}
            onChange={update("email")}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="member-password">Temporary password</Label>
          {/* Plain text on purpose: the admin chooses it and has to pass it on. autoComplete
              off keeps the browser from saving it as the admin's own password. */}
          <Input
            id="member-password"
            type="text"
            required
            minLength={MIN_PASSWORD}
            maxLength={128}
            autoComplete="off"
            spellCheck={false}
            aria-describedby="member-password-hint"
            className="font-mono"
            value={form.password}
            onChange={update("password")}
          />
          <p id="member-password-hint" className="text-xs text-muted-foreground">
            At least {MIN_PASSWORD} characters. Share it with them privately.
          </p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="member-role">Role</Label>
          <select
            id="member-role"
            className={SELECT}
            aria-describedby="member-role-help"
            value={form.role}
            onChange={update("role")}
          >
            {(["engineer", "reviewer", "admin"] as const).map((role) => (
              <option key={role} value={role}>
                {ROLE_LABELS[role]}
              </option>
            ))}
          </select>
          <p id="member-role-help" className="text-xs text-muted-foreground">
            {ROLE_HELP[form.role]}
          </p>
        </div>
      </div>
      <div className="flex gap-2">
        <Button type="submit" disabled={add.isPending}>
          {add.isPending ? "Adding…" : "Add to team"}
        </Button>
        <Button type="button" variant="ghost" onClick={onDone} disabled={add.isPending}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
