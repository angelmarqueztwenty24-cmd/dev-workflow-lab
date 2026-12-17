import { defineConfig, devices } from "@playwright/test";

// Ports inside the repo's 47100-47199 block. They are deliberately not in infra/ports.env:
// they only exist while the browser tests run, and never collide with the dev servers.
const WEB = 47195;
const BFF = 47196;

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  reporter: [["list"]],
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${WEB}`,
    screenshot: "off",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
    },
  ],
  webServer: [
    {
      command: "pnpm exec tsx e2e/fake-bff.ts",
      url: `http://127.0.0.1:${BFF}/api/me`,
      env: { E2E_BFF_PORT: String(BFF) },
      reuseExistingServer: false,
    },
    {
      command: "pnpm exec vite --bypass-lock",
      // --bypass-lock: Vite allows one dev server per project, and yours (just ui-dev) may be running.
      url: `http://127.0.0.1:${WEB}`,
      env: { LAB_WEB_PORT: String(WEB), LAB_BFF_URL: `http://127.0.0.1:${BFF}` },
      reuseExistingServer: false,
    },
  ],
});
