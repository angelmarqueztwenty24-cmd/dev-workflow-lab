import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The browser only talks to this origin. /auth and /api are forwarded to the BFF, so the
// session cookie is first-party and no CORS is needed. Tokens never reach the page (ADR 0008).
const bff = process.env.LAB_BFF_URL ?? "http://127.0.0.1:47104";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    host: "127.0.0.1",
    port: Number(process.env.LAB_WEB_PORT ?? 47105),
    strictPort: true,
    proxy: {
      "/auth": { target: bff },
      "/api": { target: bff },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
});
