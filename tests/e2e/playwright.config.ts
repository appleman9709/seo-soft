import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 15_000,
  reporter: "list",
  use: { browserName: "chromium", baseURL: "http://127.0.0.1:13100", trace: "off" },
  webServer: {
    command: "exec .venv/bin/python -m scripts.dev --production --no-infra",
    cwd: fileURLToPath(new URL("../..", import.meta.url)),
    url: "http://127.0.0.1:13100/health/ready",
    env: { SEO_API_PORT: "18100", SEO_WEB_PORT: "13100", SEO_DEV_AUTH_ENABLED: "true", NEXT_TELEMETRY_DISABLED: "1" },
    reuseExistingServer: false,
    timeout: 60_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
  },
});
