import { QueryClient } from "@tanstack/react-query";
import { ApiError } from "./api.ts";

/**
 * One policy for every query: a 4xx answer is final (retrying a 401 or 404 cannot change it),
 * while a network failure or a 5xx may be transient, so try up to twice more with backoff.
 */
export function createQueryClient({ retryDelay }: { retryDelay?: number } = {}) {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failureCount, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) &&
          failureCount < 2,
        retryDelay: retryDelay ?? ((attempt) => Math.min(1000 * 2 ** attempt, 4000)),
        refetchOnWindowFocus: false,
        staleTime: 30_000,
      },
    },
  });
}
