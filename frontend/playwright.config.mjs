import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const repoRoot = resolve(frontendRoot, "..");

const LEGACY_PORT = 4173;
const NEXT_PORT = 5174;

export default defineConfig({
  testDir: "./browser-tests",
  testIgnore: ["**/runtime/**"],
  fullyParallel: false,
  workers: 1,
  projects: [
    {
      // 旧版：跑原有全部 spec，但排除新版专属与工具目录，
      // 这样「旧版基线 64 passed」这个数字保持纯净可比。
      name: "legacy",
      testIgnore: ["**/runtime/**", "**/next-*.spec.mjs", "**/helpers/**"],
      use: { ...devices["Desktop Chrome"], baseURL: `http://127.0.0.1:${LEGACY_PORT}` },
    },
    {
      // 新版：只跑新版专属 spec 与对照工具。oracle 对照 spec 用 `oracle-*` 前缀，
      // 同时纳入两个 project（见计划 4 起）。
      name: "next",
      // 只收集 helpers/ 下的**测试**文件。写 `**/helpers/**` 会把
      // request-trace.mjs 这类实现模块也当成测试文件收集，而 Playwright 禁止
      // 测试文件 import 测试文件（"should not import test file"），会导致
      // 整个 next 项目收集失败、0 测试运行。
      testMatch: ["**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/*.test.mjs"],
      use: { ...devices["Desktop Chrome"], baseURL: `http://127.0.0.1:${NEXT_PORT}` },
    },
  ],
  use: {
    locale: "zh-CN",
    trace: "retain-on-failure",
  },
  webServer: process.env.STORYIDE_BROWSER_URL
    ? undefined
    : [
        {
          command: `python -m uvicorn backend.main:app --host 127.0.0.1 --port ${LEGACY_PORT}`,
          cwd: repoRoot,
          env: {
            NOTES_DIR: resolve(repoRoot, ".playwright-data"),
            PORT: String(LEGACY_PORT),
          },
          url: `http://127.0.0.1:${LEGACY_PORT}/health`,
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
        },
        {
          command: `npm run dev:app -- --port ${NEXT_PORT}`,
          cwd: frontendRoot,
          env: { STORYIDE_API_URL: `http://127.0.0.1:${LEGACY_PORT}` },
          url: `http://127.0.0.1:${NEXT_PORT}/app.html`,
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
        },
      ],
});
