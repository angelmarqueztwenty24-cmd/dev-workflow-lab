import { createApiClient } from "@lab/contracts";

/** A cross-site form or image cannot add a custom header, so the BFF requires one on writes. */
export const CSRF_HEADER = "X-Requested-With";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** Same-origin URL for a path, also valid in tests where fetch needs an absolute URL. */
export function siteUrl(path: string): string {
  return `${window.location.origin}${path}`;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** The session is gone or was never there. A state to show, not a failure to report. */
export class UnauthorizedError extends ApiError {
  constructor() {
    super(401, "Your session has ended. Sign in again.");
    this.name = "UnauthorizedError";
  }
}

function createWebApi() {
  // No token here, ever: the browser holds only a cookie, and the BFF adds the bearer token.
  // fetch is looked up per call, not captured at import time, so anything that replaces the
  // global later (a test server, a polyfill) is honoured.
  const client = createApiClient({
    baseUrl: siteUrl("/api"),
    fetch: (request) => globalThis.fetch(request),
  });
  client.use({
    onRequest({ request }) {
      if (!SAFE_METHODS.has(request.method)) request.headers.set(CSRF_HEADER, "lab");
      return request;
    },
    onError() {
      return new ApiError(0, "Cannot reach the server. Check your connection.");
    },
  });
  return client;
}

export const api = createWebApi();

const HIDDEN_LOCATIONS = new Set(["body", "query", "path"]);

function messageFrom(status: number, error: unknown): string {
  if (typeof error === "object" && error !== null && "detail" in error) {
    const { detail } = error as { detail: unknown };
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { loc?: unknown[]; msg?: string };
      const where = (first.loc ?? []).filter((p) => !HIDDEN_LOCATIONS.has(String(p))).join(".");
      if (first.msg) return where ? `${where}: ${first.msg}` : first.msg;
    }
  }
  return status >= 500
    ? `The server had a problem (${status}). Try again.`
    : `Request failed (${status}).`;
}

/** Turn an openapi-fetch result into its data, or throw an error a person can read. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  const { response } = result;
  if (response.ok) return result.data as T;
  if (response.status === 401) throw new UnauthorizedError();
  throw new ApiError(response.status, messageFrom(response.status, result.error));
}
