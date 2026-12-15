// Types and a typed client for the Lab API, generated from packages/contracts/openapi.json.
//
// Do not edit schema.d.ts by hand: `just gen-ts` rewrites it, and a test fails when it is stale.

import createClient from "openapi-fetch";
import type { paths } from "./schema.d.ts";

export type { components, operations, paths } from "./schema.d.ts";

export interface ApiClientOptions {
  /** Where the API lives, for example http://127.0.0.1:47101 */
  baseUrl: string;
  /** Called before every request. Return nothing for an anonymous call. */
  token?: () => string | undefined | Promise<string | undefined>;
  /** Replace the network, for tests and for routing through another in-process app. */
  fetch?: (request: Request) => Promise<Response>;
}

/**
 * A client whose paths, parameters and results are checked against the contract at compile
 * time: `api.GET("/documents", { params: { query: { limit: 5 } } })` type-checks, a misspelled
 * path or parameter does not.
 */
export function createApiClient(options: ApiClientOptions) {
  const client = createClient<paths>({
    baseUrl: options.baseUrl,
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  client.use({
    async onRequest({ request }) {
      const token = await options.token?.();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      return request;
    },
  });
  return client;
}
