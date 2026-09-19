import { defineConfig, devices } from "@playwright/test";
import { existsSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const repoRoot = resolve(frontendRoot, "..");

const LEGACY_PORT = 4173;
const NEXT_PORT = 5174;

// STORYIDE_BROWSER_URL 指向一个已在运行的旧版实例：设置后不启动任何 webServer，
// 并由 legacy project 直接使用该地址（docs/implementation/rebuild-progress.md 中有多条
// 依赖此变量的实测命令）。新版 project 的地址固定为 NEXT_PORT，不受它影响。
const externalBaseURL = process.env.STORYIDE_BROWSER_URL;

// 两侧地址从**同一处**导出，供 oracle 对照 spec 手工开第二个 context 时使用。
// 硬编码在 spec 里会在端口或外部实例变更时悄悄指向别处——那时对照会退化成
// 「拿同一个应用跟自己比」（两条 trace 相同、diff 为空），而它不会报错，只会**假通过**。
export const LEGACY_BASE_URL = externalBaseURL || `http://127.0.0.1:${LEGACY_PORT}`;
export const NEXT_BASE_URL = `http://127.0.0.1:${NEXT_PORT}`;

// 新版 dev server 依赖仓库外字体载荷（frontend/public/fonts/*.woff2，约 30MB，不进 git，
// 需先跑 fonts:setup）。而 webServer 是 **顶层** 选项，对 --project=legacy 同样生效：
// 若在这里不判断，一次 legacy-only 运行也会因缺少载荷而整体失败，把冻结的旧版基线
// 一起拖红——这正是「本地全绿、干净检出全红」的来源。载荷缺失时跳过 next 的 dev server，
// 由 next-shell.spec.mjs 的前置断言给出点名 fonts:setup 的明确失败。
const fontPayloadDir = resolve(frontendRoot, "public", "fonts");
const hasFontPayload =
  existsSync(resolve(frontendRoot, "src", "design", "fonts.css")) &&
  existsSync(fontPayloadDir) &&
  readdirSync(fontPayloadDir).some((name) => name.endsWith(".woff2"));

export default defineConfig({
  testDir: "./browser-tests",
  testIgnore: ["**/runtime/**"],
  fullyParallel: false,
  workers: 1,
  // 旧版基线的偶发失败是负载竞态：四次干净跑出 74/0、73/1、73/1、72/2，
  // 每次都是某个被打桩的用例「点击后元素 5 秒内没出现」（详见
  // docs/implementation/react-rewrite-plan-1.md §3 脚注）。默认 5 秒在负载下不够，
  // 这里放宽到 15 秒。
  //
  // 刻意不加 retries：本项目唯一的客观验收手段是旧版基线的 oracle 对照，
  // 重试会把真实的 oracle 差异一起吞掉，让门禁在回归面前仍然变绿。
  expect: { timeout: 15_000 },
  projects: [
    {
      // 旧版：跑原有全部 spec，但排除新版专属与工具目录，
      // 这样「旧版基线 74 passed」这个数字保持纯净可比。
      name: "legacy",
      testIgnore: ["**/runtime/**", "**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/**"],
      use: {
        ...devices["Desktop Chrome"],
        baseURL: LEGACY_BASE_URL,
      },
    },
    {
      // 新版：只跑新版专属 spec 与对照工具。oracle 对照 spec 用 `oracle-*` 前缀，
      // **只在 next 下运行**：spec 内部自己开第二个 context 取 legacy 一侧，
      // 因此 legacy project 必须用 testIgnore 排除它，否则两个 context 都会落在
      // 4173 上，产出两条相同的 trace 与一个空 diff——那是「空对空假通过」。
      name: "next",
      // 只收集 helpers/ 下的**测试**文件。写 `**/helpers/**` 会把
      // request-trace.mjs 这类实现模块也当成测试文件收集，而 Playwright 禁止
      // 测试文件 import 测试文件（"should not import test file"），会导致
      // 整个 next 项目收集失败、0 测试运行。
      testMatch: ["**/next-*.spec.mjs", "**/oracle-*.spec.mjs", "**/helpers/*.test.mjs"],
      use: { ...devices["Desktop Chrome"], baseURL: NEXT_BASE_URL },
    },
  ],
  use: {
    locale: "zh-CN",
    trace: "retain-on-failure",
  },
  webServer: externalBaseURL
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
        // 载荷缺失时整条入口不出现：next 项目改由 next-shell.spec.mjs 的前置断言失败，
        // 报错文案里带 fonts:setup，而不是让 Playwright 空等 webServer 120 秒。
        ...(hasFontPayload
          ? [
              {
                command: `npm run dev:app -- --port ${NEXT_PORT}`,
                cwd: frontendRoot,
                env: { STORYIDE_API_URL: `http://127.0.0.1:${LEGACY_PORT}` },
                url: `http://127.0.0.1:${NEXT_PORT}/app.html`,
                reuseExistingServer: !process.env.CI,
                timeout: 120_000,
              },
            ]
          : []),
      ],
});
