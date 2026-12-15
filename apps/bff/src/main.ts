import { serve } from "@hono/node-server";
import { createApp } from "./app.ts";
import { loadConfig } from "./config.ts";
import { SessionStore } from "./session.ts";

const { config, port } = loadConfig(process.env);
const store = new SessionStore({ ttlMs: config.sessionTtlMs });
const app = createApp({ config, store, fetch });

// 127.0.0.1 only: the BFF is reached through the dev server or a reverse proxy, never directly
// from the network.
serve({ fetch: app.fetch, port, hostname: "127.0.0.1" }, (info) => {
  console.log(`bff listening on http://127.0.0.1:${info.port}`);
});
