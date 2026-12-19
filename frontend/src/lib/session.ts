"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type Session, setCsrfToken, unwrap } from "@/lib/api/client";

export const sessionKey = ["session"] as const;
export const systemInfoKey = ["system-info"] as const;

/** Current session, or null when logged out. Never throws for a 401. */
export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: async (): Promise<Session | null> => {
      const result = await api.GET("/auth/me");
      if (result.response.status === 401) {
        setCsrfToken(null);
        return null;
      }
      const session = unwrap(result);
      setCsrfToken(session.csrf_token);
      return session;
    },
    staleTime: 60_000,
    retry: false,
  });
}

/** Whether to show chunks, token counts, model names and cost: always for admins, otherwise
 * the user's own preference (ADR-090). The API enforces it; this only decides what to ask for. */
export function useTechnicalDetails(): boolean {
  return useSession().data?.technical_details ?? false;
}

/** Turn your own "Show technical details" preference on or off. */
export function useSetTechnicalDetails() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (on: boolean) =>
      unwrap(
        await api.PATCH("/auth/me/preferences", { body: { show_technical_details: on } }),
        "Couldn't save the preference",
      ),
    onSuccess: (session) => {
      queryClient.setQueryData(sessionKey, session);
      // Answers, documents, incidents and assessments come back with or without the details.
      void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] !== sessionKey[0] });
    },
  });
}

/** This deployment's AI provider settings. Admins only: the API refuses everyone else. */
export function useAiSettings(enabled: boolean) {
  return useQuery({
    queryKey: ["ai-settings"],
    queryFn: async () => unwrap(await api.GET("/system/ai")),
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function useSystemInfo() {
  return useQuery({
    queryKey: systemInfoKey,
    queryFn: async () => unwrap(await api.GET("/system/info")),
    staleTime: 5 * 60_000,
  });
}

type LoginInput = { email: string; password: string };
type RegisterInput = LoginInput & { org_name: string; full_name: string };

function useSessionMutation<TInput>(call: (input: TInput) => Promise<Session>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (session) => {
      setCsrfToken(session.csrf_token);
      queryClient.setQueryData(sessionKey, session);
    },
  });
}

export function useLogin() {
  return useSessionMutation(async (body: LoginInput) =>
    unwrap(await api.POST("/auth/login", { body }), "Login failed"),
  );
}

export function useRegister() {
  return useSessionMutation(async (body: RegisterInput) =>
    unwrap(await api.POST("/auth/register", { body }), "Registration failed"),
  );
}

type ChangePasswordInput = { current_password: string; new_password: string };

/**
 * Change your own password. The server signs out your other sessions and returns a
 * fresh one for this browser, with a new CSRF token (ADR-073), which is stored here.
 */
export function useChangePassword() {
  return useSessionMutation(async (body: ChangePasswordInput) =>
    unwrap(await api.POST("/auth/password", { body }), "Couldn't change the password"),
  );
}

export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { response } = await api.POST("/auth/logout");
      // 401 means the session had already expired: that's still "logged out".
      if (!response.ok && response.status !== 401) {
        throw new ApiError(response.status, "Logout failed");
      }
    },
    onSuccess: () => {
      setCsrfToken(null);
      queryClient.setQueryData(sessionKey, null);
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== sessionKey[0] });
    },
  });
}
