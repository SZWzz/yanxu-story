import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const repoRoot = resolve(frontendRoot, "..");

export default defineConfig({
  testDir: "./browser-tests/runtime",
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: process.env.STORYIDE_BROWSER_URL || "http://127.0.0.1:4174",
    locale: "zh-CN",
    trace: "retain-on-failure",
  },
  webServer: process.env.STORYIDE_BROWSER_URL
    ? undefined
    : {
        command: "python -m uvicorn backend.main:app --host 127.0.0.1 --port 4174",
        cwd: repoRoot,
        env: {
          NOTES_DIR: resolve(repoRoot, ".playwright-data", "agent-runtime"),
          PORT: "4174",
          STORYIDE_AGENT_RUNTIME: "pydanticai",
        },
        url: "http://127.0.0.1:4174/health",
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
      },
});
