import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./browser-tests",
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "retain-on-failure",
    channel: "chrome",
  },
  webServer: {
    command: "node ../scripts/preview.mjs --port 4173",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: false,
  },
});
