import type { components } from "@lab/contracts";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, CSRF_HEADER, siteUrl, UnauthorizedError, unwrap } from "./api.ts";

export type Me = components["schemas"]["Me"];
export type SessionStatus = "loading" | "signed-in" | "signed-out" | "error";

export const SESSION_KEY = ["session"] as const;

/** Who am I? 401 is an answer ("nobody"), not an error. */
export function useSession() {
  const query = useQuery({
    queryKey: SESSION_KEY,
    staleTime: 5 * 60_000,
    queryFn: async (): Promise<Me | null> => {
      try {
        return unwrap(await api.GET("/me"));
      } catch (error) {
        if (error instanceof UnauthorizedError) return null;
        throw error;
      }
    },
  });
  const status: SessionStatus = query.isPending
    ? "loading"
    : query.isError
      ? "error"
      : query.data
        ? "signed-in"
        : "signed-out";
  return { status, me: query.data ?? undefined, error: query.error, refetch: query.refetch };
}

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const response = await fetch(siteUrl("/auth/logout"), {
        method: "POST",
        headers: { [CSRF_HEADER]: "lab" },
      });
      if (!response.ok && response.status !== 401) {
        throw new ApiError(response.status, "Could not sign out. Try again.");
      }
    },
    onSuccess: () => {
      // Nothing fetched for the previous person may stay in memory for the next one.
      client.removeQueries({ predicate: (q) => q.queryKey[0] !== SESSION_KEY[0] });
      client.setQueryData(SESSION_KEY, null);
    },
  });
}

/** Where to send someone to sign in, remembering the page they wanted (same-site paths only). */
export function loginUrl(returnTo: string): string {
  const safe =
    returnTo.startsWith("/") && !returnTo.startsWith("//") && !returnTo.startsWith("/\\")
      ? returnTo
      : "/";
  return `/auth/login?returnTo=${encodeURIComponent(safe)}`;
}
