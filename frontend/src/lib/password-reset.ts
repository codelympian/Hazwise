"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, errorMessage, setCsrfToken } from "@/lib/api/client";
import { sessionKey } from "@/lib/session";

/**
 * Ask for a reset link (ADR-091). The API answers the same for every address, so a
 * success here never says whether the account exists.
 */
export function useRequestPasswordReset() {
  return useMutation({
    mutationFn: async (email: string) => {
      const { response, error } = await api.POST("/auth/password-reset", { body: { email } });
      if (!response.ok) {
        throw new ApiError(response.status, errorMessage(error, "Couldn't send the email. Try again."));
      }
    },
  });
}

type ResetInput = { token: string; new_password: string };

/** Set a new password from the emailed link. The server ends every session, this one included. */
export function useResetPassword() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: ResetInput) => {
      const { response, error } = await api.POST("/auth/password-reset/confirm", { body });
      if (!response.ok) {
        throw new ApiError(response.status, errorMessage(error, "Couldn't reset the password."));
      }
    },
    onSuccess: () => {
      setCsrfToken(null);
      queryClient.setQueryData(sessionKey, null);
    },
  });
}

/** The token from a link like /reset-password#token=…, or null when it has none. */
export function tokenFromHash(hash: string): string | null {
  const token = new URLSearchParams(hash.replace(/^#/, "")).get("token");
  return token && token.trim() ? token.trim() : null;
}
