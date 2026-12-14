"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type components, unwrap } from "@/lib/api/client";

export type Member = components["schemas"]["UserOut"];
export type NewMember = components["schemas"]["CreateUserRequest"];
type Role = Member["role"];

export const teamKey = ["team"] as const;

/** The same minimum the API enforces (backend/app/schemas/auth.py). */
export const MIN_PASSWORD = 10;

export const ROLE_LABELS: Record<Role, string> = {
  admin: "Admin",
  reviewer: "Reviewer",
  engineer: "Engineer",
};

/** What each role adds, matching the server's role checks (ADR-050 and the incident and assessment workflows). */
export const ROLE_HELP: Record<Role, string> = {
  engineer: "Asks the HSE Assistant, uploads documents and drafts job risk assessments.",
  reviewer: "Everything an engineer can do, plus reviewing extracted incidents and approving or returning assessments.",
  admin: "Everything a reviewer can do, plus editing risk rules and the risk matrix, and managing the team.",
};

/** Users are listed and added by admins only (ADR-012: POST /users, always into the admin's own org). */
export function canManageTeam(role: Role | undefined): boolean {
  return role === "admin";
}

const ROLE_ORDER: Record<Role, number> = { admin: 0, reviewer: 1, engineer: 2 };

/** Admins first, then reviewers, then engineers; by name within a role. The API returns no set order. */
export function sortMembers(members: readonly Member[]): Member[] {
  return [...members].sort(
    (a, b) => ROLE_ORDER[a.role] - ROLE_ORDER[b.role] || a.full_name.localeCompare(b.full_name),
  );
}

export function useTeam(enabled: boolean) {
  return useQuery({
    queryKey: teamKey,
    queryFn: async () => unwrap(await api.GET("/users"), "Couldn't load the team"),
    enabled,
  });
}

export function useAddMember() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: NewMember) => unwrap(await api.POST("/users", { body }), "Couldn't add the member"),
    onSuccess: (member) => {
      // Show the new member at once, then confirm against the server.
      queryClient.setQueryData<Member[]>(teamKey, (current) => (current ? [...current, member] : current));
      void queryClient.invalidateQueries({ queryKey: teamKey });
    },
  });
}
