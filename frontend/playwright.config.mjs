import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./browser-tests",
  globalSetup: "./playwright.global.mjs",
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "retain-on-failure",
    channel: "chrome",
  },
});
