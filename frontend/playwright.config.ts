import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  workers: 2,
  retries: 0,
  timeout: 15000,
  reporter: "list",
  outputDir: process.env.AIQL_UI_TEST_OUTPUT ?? join(tmpdir(), "aiql-dashboard-browser-tests"),
  use: { browserName: "chromium", viewport: { width: 1440, height: 960 } },
  projects: [
    // Interactions run against the Vite dev server with the synthetic fixture.
    { name: "ui", testIgnore: /csp\.spec\.ts/, use: { baseURL: "http://127.0.0.1:4174" } },
    // The CSP check runs the built bundle under the production policy.
    { name: "production-csp", testMatch: /csp\.spec\.ts/, use: { baseURL: "http://127.0.0.1:4175" } },
  ],
  webServer: [
    {
      command: "node node_modules/vite/bin/vite.js --mode fixture --host 127.0.0.1 --port 4174 --strictPort",
      url: "http://127.0.0.1:4174",
      reuseExistingServer: false,
      timeout: 20000,
    },
    {
      // Serves AIQL_DASHBOARD_WEB_OUT_DIR (or the committed artifact) with the real CSP; build first.
      command: "node node_modules/vite/bin/vite.js preview --mode fixture --host 127.0.0.1 --port 4175 --strictPort",
      url: "http://127.0.0.1:4175",
      reuseExistingServer: false,
      timeout: 20000,
    },
  ],
});
