# React 重写 · 计划 1：骨架、设计系统与行为清单

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立一个可启动的新 React 应用、一套可用的设计系统基础、一份机械推导出的行为清单，以及旧版/新版的对照脚手架。

**Architecture:** 新版应用源码放在 `frontend/src/`，与冻结的旧版（`app.js`、`index.html`、`agent-react.js`）并存。新版使用独立的 Vite 配置（`vite.app.config.mjs`）与 Playwright project，通过把 `/api` 代理到承载旧版的同一个 FastAPI 后端，实现两版可同时运行并逐屏对照。行为清单从 `index.html` 的 Alpine 指令与 `tests/test_story_ui.py` 的断言机械提取，作为后续所有计划的验收依据。

**Tech Stack:** Vite 6、React 19、TypeScript 5、Tailwind CSS v4、Vitest、Playwright、beautiful-ui（registry 复制）、iconoir-react、思源黑体（自托管）

**上游设计：** [`2026-09-19-react-rewrite-design.md`](../specs/2026-09-19-react-rewrite-design.md)

## Global Constraints

- **后端零改动。** 不得修改 `backend/` 下任何文件，不得新增或修改 API 路由（现有 166 条 `/api/*` 已完整）。
- **旧版整体冻结。** 不得修改 `frontend/app.js`、`frontend/index.html`、`frontend/react/`、`frontend/editor-*.js`、`frontend/story-*.js`、`frontend/story-language-service.js`。它们是对照基准。
- **`frontend/agent-react.js` 是构建产物，且不在 git 中**（见 `.gitignore:66`）。它由 `npm run build` 从 `frontend/react/` 生成。**冻结的是源码，不是产物。** 因此对照旧版前必须先 `npm run build` 重建——磁盘上遗留的旧产物可能与源码不一致，用它对照等于对照一个不可复现的状态。不要手工编辑它，也不要试图单独提交它。
- **硬纪律 1：每个可见表面只有一个渲染 owner。** 禁止双渲染，禁止用 `MutationObserver` 删除旧 DOM，禁止把 DOM 当业务事实源。
- **硬纪律 2：状态变更必须显式通知。** 禁止定时器轮询快照，禁止「每次调用后重播全量快照」。本计划内不得出现 `setInterval` 驱动的状态广播。
- **硬纪律 3：异步请求一律带 generation 令牌，迟到响应丢弃。**
- **文档 draft 绝不进 query cache。** query 只负责列表与元数据。
- **service 层只返回数据**：不发事件、不碰 store、不碰 DOM。
- **不引入**：Redux、React Router、任何第二个数据源。
- **不加载远程字体、图片、图标或 CDN 运行时。** 全部自托管。
- **思源黑体字重限定 3 档以内**（400 / 500 / 700）。
- **主 chunk 不得包含 `three` / `gsap` / `ogl`。** Backgrounds 类一律 `React.lazy`。
- **react-bits 组件只能从设计文档 §7.6 清单导入**，不得自由引入。
- **beautiful-ui 是交互原语权威**，react-bits 只补动效与点缀；`PromptBar` 采用 beautiful-ui 版本。
- 所有界面文案与注释使用中文，与现有代码库一致。

---

## 文件结构

本计划产出的文件及其职责：

| 路径 | 职责 |
| --- | --- |
| `frontend/vite.app.config.mjs` | 新版应用的 Vite 配置：dev server、`/api` 代理、构建输出 |
| `frontend/app.html` | 新版宿主页面（切换时将成为 `index.html`） |
| `frontend/src/main.tsx` | 新版唯一入口 |
| `frontend/src/design/globals.css` | beautiful-ui 基础层（一次性全量引入，不得裁剪 token 块） |
| `frontend/src/design/fonts.css` | 思源黑体 `@font-face` + `unicode-range` 声明 |
| `frontend/public/fonts/` | 分包后的 woff2 载荷（由脚本生成，**不进 git**） |
| `frontend/scripts/fetch-cjk-font.py` | 获取思源黑体、切成 `unicode-range` 分片并生成 CSS 契约 |
| `frontend/src/shell/AppShell.tsx` | 应用外壳（本计划只做最小可渲染版本） |
| `frontend/tsconfig.app.json` | 新版 TS 配置，覆盖 `src/**` |
| `frontend/vitest.config.mjs` | 单元测试配置 |
| `frontend/playwright.config.mjs` | 修改：增加 `legacy` / `next` 两个 project 与第二个 webServer |
| `frontend/browser-tests/next-shell.spec.mjs` | 新版冒烟测试 |
| `frontend/browser-tests/helpers/request-trace.mjs` | oracle 对照用的请求序列记录与 diff 工具 |
| `frontend/scripts/extract-alpine-inventory.mjs` | 从 `index.html` 提取 Alpine 指令清单 |
| `frontend/scripts/extract-ui-test-inventory.mjs` | 从 `tests/test_story_ui.py` 断言提取行为清单 |
| `frontend/scripts/check-discipline.mjs` | 三条硬纪律的静态检查 |
| `docs/implementation/behavior-inventory.md` | **行为清单·机械提取部分**（主要交付物，由脚本生成，勿手改） |
| `docs/implementation/behavior-contracts.md` | 行为清单·语义契约（人工维护，按 `BI-` ID 引用生成物） |
| `docs/implementation/beautiful-ui-adaptations.md` | beautiful-ui 原语适配台账与图标对照（人工维护） |

---

### Task 1: 新版应用骨架可构建

建立独立于旧版的新应用骨架与构建链路。本任务结束时，`npm run build:app` 应产出可打开的页面。

**Files:**

- Create: `frontend/vite.app.config.mjs`
- Create: `frontend/app.html`
- Create: `frontend/src/main.tsx`
- Create: `frontend/src/shell/AppShell.tsx`
- Create: `frontend/tsconfig.app.json`
- Create: `frontend/vitest.config.mjs`
- Modify: `frontend/package.json`

**Interfaces:**

- Produces: `AppShell` 组件（默认导出，无 props）；`@app/*` 路径别名指向 `frontend/src/*`

- [ ] **Step 1: 创建新版 Vite 配置**

创建 `frontend/vite.app.config.mjs`：

```javascript
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

// 开发时根路径默认落到冻结的 legacy index.html（Vite 对 root 下的 index.html 有此约定），
// 那会把一个半可用的旧版页面呈现在新应用的端口上，极易被误判成新版坏了。
// 这里把根路径重定向到真正的新版宿主。仅影响 dev server，不影响构建产物。
const redirectRootToApp = {
  name: "storyide-redirect-root-to-app",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      if (req.url === "/" || req.url === "/index.html") {
        res.writeHead(302, { Location: "/app.html" });
        res.end();
        return;
      }
      next();
    });
  },
};

// 新版应用独立于 vite.config.mjs（旧版 lib 构建），二者并存至切换阶段。
export default defineConfig({
  root,
  plugins: [react(), tailwindcss(), redirectRootToApp],
  resolve: {
    alias: { "@app": resolve(root, "src") },
  },
  server: {
    port: 5174,
    strictPort: true,
    // 显式绑定 IPv4 回环。本机 node v22 下 Vite 默认只监听 [::1]，
    // 而 Playwright 的 baseURL 与 uvicorn 后端都用 127.0.0.1，不显式绑定会连不上。
    host: "127.0.0.1",
    // 把 API 转发到承载旧版的同一个 FastAPI 后端，使两版可同时运行。
    proxy: {
      "/api": {
        target: process.env.STORYIDE_API_URL || "http://127.0.0.1:4173",
        changeOrigin: true,
      },
    },
  },
  build: {
    // 不能放在 frontend/dist/ 下：旧版构建 frontend/build.mjs:31 会
    // rm(frontend/dist, {recursive:true})，把新版产物一并删除。
    outDir: resolve(root, "dist-app"),
    emptyOutDir: true,
    rollupOptions: {
      input: resolve(root, "app.html"),
    },
  },
});
```

- [ ] **Step 2: 创建新版宿主页面**

创建 `frontend/app.html`。切换阶段此文件将取代 `index.html`，因此 PWA 元数据必须现在就补齐——否则接管那一刻，图标、可安装性、状态栏配色会一起消失。

**一层容易漏掉的契约**：`__APP_NAME__` 与 `__APP_VERSION__` 是**服务端占位符**，由 `backend/main.py:626` 在提供 HTML 时替换。**必须原样保留，不要硬编码应用名**，否则品牌配置失效。

**不要照搬** `index.html` 里的 `<script src="/static/vendor/tailwindcss/tailwind.min.js">`——旧版用的是浏览器版 Tailwind，新版走 `@tailwindcss/vite` 构建期编译，两者不能共存。

```html
<!doctype html>
<!-- __APP_NAME__ / __APP_VERSION__ 由 backend/main.py:626 在服务端替换，勿硬编码应用名。
     切换阶段本文件取代 index.html，因此 PWA 元数据在此一次性补齐。 -->
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
    <title>__APP_NAME__</title>

    <!-- Favicon -->
    <link rel="icon" type="image/svg+xml" href="/static/favicon.svg" />
    <link rel="icon" type="image/png" sizes="32x32" href="/static/favicon-32.png" />
    <link rel="icon" type="image/png" sizes="16x16" href="/static/favicon-16.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/static/apple-touch-icon.png" />

    <!-- PWA Manifest（从根路径提供，使 service worker 不会缓存过期的应用名） -->
    <link rel="manifest" href="/manifest.json" />

    <!-- PWA Meta Tags -->
    <meta name="application-name" content="__APP_NAME__" />
    <meta name="description" content="A local-first workspace for long-form writing" />
    <meta name="apple-mobile-web-app-capable" content="yes" />
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
    <meta name="apple-mobile-web-app-title" content="__APP_NAME__" />
    <meta name="mobile-web-app-capable" content="yes" />
    <meta name="theme-color" content="#2563EB" />
    <meta name="msapplication-TileColor" content="#2563EB" />
    <meta name="msapplication-tap-highlight" content="no" />
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

与旧宿主的两处**有意差异**，记录在此以免日后被当成疏漏：

- `lang` 由 `en` 改为 `zh-CN`（旧版声明英文却承载中文内容）；
- `viewport` 增加 `viewport-fit=cover`，为后续移动端安全区适配做准备。

- [ ] **Step 3: 创建最小 AppShell**

创建 `frontend/src/shell/AppShell.tsx`：

```tsx
export default function AppShell() {
  return (
    <div data-react-app="true" className="flex h-screen w-screen items-center justify-center">
      <p>StoryIDE 新版应用已启动</p>
    </div>
  );
}
```

`data-react-app="true"` 是冒烟测试与后续「只有一个渲染 owner」静态检查的锚点，不要改名。

- [ ] **Step 4: 创建入口**

创建 `frontend/src/main.tsx`：

```tsx
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AppShell from "@app/shell/AppShell";

const container = document.getElementById("root");
if (!(container instanceof HTMLElement)) {
  throw new Error("找不到 #root 挂载点");
}

createRoot(container).render(
  <StrictMode>
    <AppShell />
  </StrictMode>,
);
```

- [ ] **Step 5: 创建 TS 与 Vitest 配置**

创建 `frontend/tsconfig.app.json`：

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "strict": true,
    "noEmit": true,
    "skipLibCheck": true,
    "allowJs": false,
    "types": ["vite/client"],
    "paths": { "@app/*": ["./src/*"] }
  },
  "include": ["src/**/*.ts", "src/**/*.tsx"]
}
```

创建 `frontend/vitest.config.mjs`：

```javascript
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@app": resolve(root, "src") } },
  test: {
    // Testing Library 需要 DOM；beautiful-ui 组件依赖计算样式与 class 契约。
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
```

- [ ] **Step 6: 安装依赖并登记脚本**

```bash
npm --prefix frontend install --save-dev \
  tailwindcss@^4 @tailwindcss/vite@^4 vitest@^3 @testing-library/react@^16 jsdom@^26
```

修改 `frontend/package.json` 的 `scripts`，新增（不要改动或删除任何已有脚本）：

```json
    "dev:app": "vite --config vite.app.config.mjs",
    "build:app": "vite build --config vite.app.config.mjs",
    "typecheck:app": "tsc --noEmit -p tsconfig.app.json",
    "test:unit:app": "vitest run --config vitest.config.mjs"
```

- [ ] **Step 7: 验证构建通过**

Run: `npm --prefix frontend run build:app`
Expected: 构建成功，且 `frontend/dist-app/app.html` 存在。用 `ls frontend/dist-app/app.html` 确认。

随后验证旧版构建不会破坏它（这是 `dist-app` 这个命名存在的原因）：

Run: `npm --prefix frontend run build && ls frontend/dist-app/app.html`
Expected: 旧版构建成功，且 `frontend/dist-app/app.html` **仍然存在**。

- [ ] **Step 8: 验证类型检查通过**

Run: `npm --prefix frontend run typecheck:app`
Expected: 无输出（退出码 0）

- [ ] **Step 9: 提交**

```bash
git add frontend/vite.app.config.mjs frontend/app.html frontend/src frontend/tsconfig.app.json frontend/vitest.config.mjs frontend/package.json frontend/package-lock.json
git commit -m "feat(app): 新增 React 重写版应用骨架与独立构建链路"
```

---

### Task 2: 双开对照脚手架

让新版与旧版能同时运行，并让 Playwright 用两个 project 分别驱动它们。这是后续所有 oracle 对照的基础设施。

**Files:**

- Modify: `frontend/playwright.config.mjs`
- Create: `frontend/browser-tests/next-shell.spec.mjs`

**Interfaces:**

- Consumes: Task 1 的 `AppShell`（`data-react-app` 锚点）
- Produces: Playwright project `legacy`（baseURL `http://127.0.0.1:4173`）与 `next`（baseURL `http://127.0.0.1:5174`）；两个 project 都可被同一份 spec 复用

- [ ] **Step 1: 先写冒烟测试（预期失败）**

创建 `frontend/browser-tests/next-shell.spec.mjs`：

```javascript
import { expect, test } from "@playwright/test";

// 新版应用的启动冒烟测试。两个 project 都会跑这份 spec：
// - legacy project 下应失败（旧版没有 data-react-app），用于证明 project 路由生效
// - next project 下应通过
test.describe("新版应用骨架", () => {
  test("挂载点渲染出 React 应用", async ({ page }) => {
    await page.goto("/app.html");
    await expect(page.locator("[data-react-app='true']")).toBeVisible();
  });

  test("页面无控制台错误", async ({ page }) => {
    const errors = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.goto("/app.html");
    await expect(page.locator("[data-react-app='true']")).toBeVisible();
    expect(errors).toEqual([]);
  });
});
```

- [ ] **Step 2: 运行测试确认失败**

Run: `npm --prefix frontend run build:app && npm --prefix frontend run test:browser:app -- next-shell`
Expected: 尚未配置项目，测试失败或找不到 webServer（RED）

- [ ] **Step 3: 改造 Playwright 配置为双 project**

把 `frontend/playwright.config.mjs` 整体替换为：

```javascript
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
      // 这样「旧版基线 74 passed」这个数字保持纯净可比。
      name: "legacy",
      testIgnore: ["**/runtime/**", "**/next-*.spec.mjs", "**/helpers/**"],
      use: { ...devices["Desktop Chrome"], baseURL: `http://127.0.0.1:${LEGACY_PORT}` },
    },
    {
      // 新版：只跑新版专属 spec 与对照工具。oracle 对照 spec 用 `oracle-*` 前缀，
      // 同时纳入两个 project（见计划 4 起）。
      name: "next",
      // 只收集 helpers/ 下的**测试**文件。写 `**/helpers/**` 会把 request-trace.mjs
      // 这类实现模块也当成测试文件收集，而 Playwright 禁止测试文件 import 测试文件
      // （"should not import test file"），导致整个 next 项目收集失败、0 测试运行。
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
```

在 `frontend/package.json` 的 `scripts` 中新增（不要改动已有脚本）：

```json
    "test:browser:app": "playwright test --config playwright.config.mjs"
```

两点说明：

- 新版 Vite server 显式指向同一个后端。`--port` 由配置注入，使 `vite.app.config.mjs` 里的 `strictPort: true` 不会因端口冲突静默换端口。
- Playwright 的 webServer 会自行拉起 Vite dev server，因此新版浏览器测试**不需要先构建**。旧版的 `test:browser` 仍需 `npm run build`（它要产出 `agent-react.js`），两者保持独立。

本计划后续所有浏览器测试命令统一用 `npm --prefix frontend run test:browser:app -- <参数>` 形式。

- [ ] **Step 4: 运行新 project 的测试确认通过**

Run: `npm --prefix frontend run test:browser:app -- next-shell --project=next`
Expected: 2 passed

- [ ] **Step 5: 验证 project 隔离生效**

Run: `npm --prefix frontend run test:browser:app -- next-shell --project=legacy`
Expected: `no tests found`（退出码非零）。这证明 `testIgnore` 把新版 spec 挡在了 legacy project 之外——**旧版基线不会被新 spec 污染**。

- [ ] **Step 6: 确认既有 legacy 测试未被破坏**

**先重建旧版 bundle**。`test:browser:app` 不会构建（新版走 Vite dev server，不需要），而 legacy project 跑的是磁盘上的 `agent-react.js`——它是构建产物且不在 git 中，可能落后于 `react/` 源码。不重建就等于对照一个不可复现的状态。

Run: `npm --prefix frontend run build`
Expected: 构建成功，`frontend/agent-react.js` 的 mtime 更新

Run: `npm --prefix frontend run test:browser:app -- --project=legacy --reporter=line`
Expected: **74 passed，0 failed**（2026-09-19 在 `d1d5d14` 上用干净 `.playwright-data` 实测）。若数量不符，说明冻结的源码状态与记录不符——**这是必须上报的基线漂移，不要靠调整测试来让它通过**。

注意：测量前必须删掉 `.playwright-data/`。残留的半截测试库会造成测试间污染，产生假的失败（本次实测中曾出现「1 failed」，清库后复测全绿）。

- [ ] **Step 7: 提交**

```bash
git add frontend/playwright.config.mjs frontend/browser-tests/next-shell.spec.mjs
git commit -m "test(app): 新增双 project 对照脚手架，新旧两版可同时驱动"
```

---

### Task 3: 设计系统基础层

引入 Tailwind v4 与 beautiful-ui 的基础样式层。**不得裁剪 `:root` / `.dark` / `@theme inline` 块**——缺了 `@theme inline`，所有 Token 驱动的 utility 类都不存在，组件会直接失效。

**Files:**

- Create: `frontend/src/design/globals.css`（来源：`/Volumes/etx/coding/beautiful-ui/app/globals.css`）
- Create: `frontend/src/design/globals.test.ts`（基础层契约测试，本任务的 RED 来源）
- Modify: `frontend/src/main.tsx`
- Create: `frontend/src/design/probe/TokenProbe.tsx`
- Create: `frontend/src/design/probe/TokenProbe.test.tsx`
- Modify: `frontend/src/shell/AppShell.tsx`
- Create: `frontend/browser-tests/next-design.spec.mjs`

**Interfaces:**

- Consumes: Task 1 的构建链路
- Produces: 全局样式入口 `@app/design/globals.css`；Token 类名（`bg-ink`、`text-ink-3`、`shadow-overlay`、`rounded-window`）可用

- [ ] **Step 1: 写探针组件**

创建 `frontend/src/design/probe/TokenProbe.tsx`：

```tsx
// 用于验证 beautiful-ui 基础层已生效：这些类名全部来自 globals.css 的 @theme inline 块，
// 若基础层被裁剪，它们不会产生任何样式。
export default function TokenProbe() {
  return (
    <div data-token-probe="true" className="rounded-window bg-ink text-ink-3 shadow-overlay">
      probe
    </div>
  );
}
```

- [ ] **Step 2: 写基础层契约测试（这才是本任务真正的 RED）**

创建 `frontend/src/design/globals.test.ts`：

```typescript
// beautiful-ui 基础层契约测试。
//
// globals.css 的 :root/.dark 变量块与 @theme inline 映射块必须完整保留：
// 只保留变量而删掉 @theme inline，bg-ink / shadow-overlay / rounded-window
// 这类 utility 会全部不存在，组件静默失去样式且没有任何报错。
// 在 jsdom 下 CSS 不参与计算，因此这里对源文件本身做契约断言；
// utility 是否真的生效由 Step 7 的浏览器验证负责。
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const cssPath = fileURLToPath(new URL("./globals.css", import.meta.url));

describe("beautiful-ui 基础层契约", () => {
  it("@theme inline 映射块存在", () => {
    expect(readFileSync(cssPath, "utf8")).toContain("@theme inline");
  });

  it("语义 token 定义存在", () => {
    const css = readFileSync(cssPath, "utf8");
    for (const token of ["--shadow-overlay", "--radius-window", "--font-sans"]) {
      expect(css, `缺少 ${token}`).toContain(token);
    }
  });

  it("暗色变体块存在", () => {
    expect(readFileSync(cssPath, "utf8")).toContain(".dark");
  });
});
```

- [ ] **Step 3: 运行测试确认失败**

Run: `npm --prefix frontend run test:unit:app`
Expected: FAIL，报错指向 `frontend/src/design/globals.css` 不存在（ENOENT）——因为 Step 4 才会引入它。

**如果测试通过了，说明 `globals.css` 已存在或断言写空，必须先查清再继续。** 不要为了推进而改动断言。

- [ ] **Step 4: 引入 beautiful-ui 基础层**

**先装 `shadow-plugin`**——`globals.css` 第 5 行是 `@import "shadow-plugin/unprefixed"`，缺了它在构建期直接报解析失败，且 `--shadow-xs…lg` 整套语义阴影都不存在：

```bash
npm --prefix frontend install shadow-plugin@^2.1.0
cp /Volumes/etx/coding/beautiful-ui/app/globals.css frontend/src/design/globals.css
wc -l frontend/src/design/globals.css
```

Expected: 约 1551 行。**逐行保留，不裁剪。** 在文件顶部添加一行注释说明来源与「不得裁剪」的约束：

```css
/* 来源：beautiful-ui/app/globals.css（MIT）。
   :root / .dark 变量与 @theme inline 块必须完整保留：
   @theme inline 负责把变量映射成 bg-ink / shadow-overlay / rounded-window 等 utility，
   仅保留变量而删掉该块会导致所有组件失去样式。 */
```

在 `frontend/src/main.tsx` 顶部新增：

```tsx
import "@app/design/globals.css";
```

- [ ] **Step 5: 运行契约测试确认通过（GREEN）**

Run: `npm --prefix frontend run test:unit:app`
Expected: 3 passed

- [ ] **Step 6: 加探针渲染守卫**

创建 `frontend/src/design/probe/TokenProbe.test.tsx`，防止有人「顺手清理」掉这些看起来没用的类名：

```tsx
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import TokenProbe from "./TokenProbe";

describe("TokenProbe", () => {
  it("保留 Token 驱动的类名", () => {
    const { container } = render(<TokenProbe />);
    const node = container.querySelector("[data-token-probe='true']");
    expect(node).not.toBeNull();
    for (const cls of ["rounded-window", "bg-ink", "text-ink-3", "shadow-overlay"]) {
      expect(node?.className, `缺少 ${cls}`).toContain(cls);
    }
  });
});
```

Run: `npm --prefix frontend run test:unit:app`
Expected: 4 passed

- [ ] **Step 7: 浏览器验证 utility 真的生效**

类名存在**不等于**样式生效——`@theme inline` 被裁剪时类名依然在，页面却静默无样式。必须验计算样式。

在 `AppShell` 中渲染 `<TokenProbe />`，创建 `frontend/browser-tests/next-design.spec.mjs`：

```javascript
import { expect, test } from "@playwright/test";

// 验证 beautiful-ui 的 @theme inline 块真的产出了 utility。
// 只断言类名存在是不够的：类名在而 utility 不存在时，页面静默无样式且不报错。
test("Token 驱动的 utility 真的生效", async ({ page }) => {
  await page.goto("/app.html");
  const probe = page.locator("[data-token-probe='true']");
  await expect(probe).toBeVisible();

  const styles = await probe.evaluate((el) => {
    const computed = getComputedStyle(el);
    return {
      radius: computed.borderTopLeftRadius,
      background: computed.backgroundColor,
      boxShadow: computed.boxShadow,
    };
  });

  // 三者分别来自 --radius-window、bg-ink、shadow-overlay。
  // 断言「不是初始值」而不是写死具体数值，避免 token 微调时测试变脆。
  expect(styles.radius, "rounded-window 未生效").not.toBe("0px");
  expect(styles.background, "bg-ink 未生效").not.toBe("rgba(0, 0, 0, 0)");
  expect(styles.boxShadow, "shadow-overlay 未生效").not.toBe("none");
});
```

Run: `npm --prefix frontend run test:browser:app -- --project=next --reporter=line`
Expected: 3 passed（next-shell 2 + next-design 1）

- [ ] **Step 8: 提交**

```bash
git add frontend/src/design frontend/src/main.tsx frontend/src/shell/AppShell.tsx frontend/browser-tests/next-design.spec.mjs frontend/package.json frontend/package-lock.json
git commit -m "feat(app): 引入 beautiful-ui 基础样式层与 Tailwind v4"
```

---

### Task 4: 思源黑体自托管与 unicode-range 分包

中文写作应用的字体子集化与常规不同：编辑器要渲染不可预知的任意正文汉字，不能按 UI 文案子集。本任务建立获取与分包流水线。

**存储约定——契约与载荷分离。** 分包产物约 30MB 二进制，**不进 git**。仓库目前零二进制块（最大的已跟踪文件是 704KB 的 `app.js`），且已有明确约定：大型 vendor 资产由脚本获取到 gitignored 目录（见 `scripts/vendor_assets.py`，它把浏览器库下载到 `frontend/vendor/`，带固定哈希与锁文件）。

| 路径 | 进 git？ | 性质 |
| --- | --- | --- |
| `frontend/src/design/fonts.css` | **是** | 契约：声明有哪些字重、哪些 Unicode 区间。类比 `package.json` |
| `frontend/public/fonts/*.woff2` | 否 | 载荷，约 30MB。类比 `node_modules` |
| `frontend/vendor/source-han/` | 否 | 源字体，95MB，下载缓存 |

代价是**新环境多一步 `fonts:setup`**。因此构建与 dev server 都必须**在字体缺失时直接报错**，而不是静默产出无字体的站点——静默失败正是本任务要避免的。

**Files:**

- Create: `frontend/scripts/fetch-cjk-font.py`
- Create: `frontend/src/design/fonts.css`（脚本生成，提交）
- Modify: `.gitignore`
- Modify: `frontend/package.json`（新增 `fonts:setup`）
- Modify: `frontend/vite.app.config.mjs`（字体守卫插件）
- Modify: `frontend/src/main.tsx`
- Modify: `frontend/src/shell/AppShell.tsx`

**Interfaces:**

- Consumes: Task 3 的全局样式入口
- Produces: `@app/design/fonts.css`；CSS 变量 `--font-sans` / `--font-mono` / `--font-cjk`；npm script `fonts:setup`

- [ ] **Step 1: 补齐 .gitignore**

在 `.gitignore` 的 vendor 区块内追加（沿用既有注释风格）：

```gitignore
# CJK 字体分包产物与源字体：由 scripts/fetch-cjk-font.py 生成，均为二进制载荷。
# 契约文件 src/design/fonts.css 仍进版本库。
frontend/public/fonts/
frontend/vendor/source-han/
```

验证：`git status --short` 中不应出现任何 `.woff2`。

- [ ] **Step 2: 写获取与分包脚本**

创建 `frontend/scripts/fetch-cjk-font.py`：

```python
#!/usr/bin/env python3
"""获取思源黑体并按 unicode-range 分包。

中文写作应用的正文包含不可预知的任意汉字，无法按 UI 文案子集化。
按 Unicode 区间切片后，浏览器只下载页面实际用到的区间。

存储约定（与 scripts/vendor_assets.py 一致）：
  源字体        frontend/vendor/source-han/   95MB，gitignored
  分包载荷      frontend/public/fonts/*.woff2 约 30MB，gitignored
  契约声明      frontend/src/design/fonts.css 提交进版本库
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent
VENDOR = FRONTEND / "vendor" / "source-han"
OUT_DIR = FRONTEND / "public" / "fonts"
CSS_PATH = FRONTEND / "src" / "design" / "fonts.css"

# Source Han Sans 2.005R，简体中文，含全部 7 个字重。
SOURCE_URL = "https://github.com/adobe-fonts/source-han-sans/releases/download/2.005R/09_SourceHanSansSC.zip"
# 首次运行前为空：脚本会下载、算出哈希、打印出来，然后要求你把它填回这里。
# 这是有意的两遍引导——先信任一次，之后每次都校验。
SOURCE_SHA256 = ""

# 思源黑体简中的实际覆盖。
RANGES = [
    (0x0020, 0x007E),   # Basic Latin（中英混排的拉丁部分）
    (0x2000, 0x206F),   # General Punctuation（中文引号、省略号）
    (0x3000, 0x303F),   # CJK Symbols and Punctuation（、。「」）
    (0x3400, 0x4DBF),   # CJK Extension A
    (0x4E00, 0x9FFF),   # CJK Unified Ideographs（常用汉字主体）
    (0xF900, 0xFAFF),   # CJK Compatibility Ideographs
    (0xFF00, 0xFFEF),   # Halfwidth and Fullwidth Forms（全角标点）
]

SLICE_SIZE = 256
WEIGHTS = {
    "400": "SourceHanSansSC-Regular.otf",
    "500": "SourceHanSansSC-Medium.otf",
    "700": "SourceHanSansSC-Bold.otf",
}


def slices() -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in RANGES:
        cursor = start
        while cursor <= end:
            stop = min(cursor + SLICE_SIZE - 1, end)
            out.append((cursor, stop))
            cursor = stop + 1
    return out


def ensure_source() -> Path:
    """下载源字体并校验哈希；返回解压目录。"""
    VENDOR.mkdir(parents=True, exist_ok=True)
    archive = VENDOR / "09_SourceHanSansSC.zip"

    if not archive.exists():
        print(f"下载源字体（约 95MB）：{SOURCE_URL}")
        with urllib.request.urlopen(SOURCE_URL) as response:
            archive.write_bytes(response.read())

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if not SOURCE_SHA256:
        sys.exit(
            "SOURCE_SHA256 尚未固定。请把下面这行填入脚本后重跑：\n"
            f'SOURCE_SHA256 = "{digest}"'
        )
    if digest != SOURCE_SHA256:
        sys.exit(f"源字体哈希不匹配。\n  期望 {SOURCE_SHA256}\n  实际 {digest}")

    extracted = VENDOR / "extracted"
    if not extracted.exists():
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(extracted)
    return extracted


def find_otf(extracted: Path, name: str) -> Path:
    matches = list(extracted.rglob(name))
    if not matches:
        sys.exit(f"压缩包内找不到 {name}")
    return matches[0]


def build_face(weight: str, source: Path, low: int, high: int) -> str:
    target = OUT_DIR / f"cjk-{weight}-{low:04x}.woff2"
    subprocess.run(
        [
            sys.executable, "-m", "fontTools.subset", str(source),
            f"--unicodes=U+{low:04X}-U+{high:04X}",
            "--flavor=woff2",
            "--layout-features=palt,vert,kern,liga",
            f"--output-file={target}",
        ],
        check=True,
    )
    return (
        f"@font-face {{\n"
        f'  font-family: "Source Han Sans SC";\n'
        f"  font-style: normal;\n"
        f"  font-weight: {weight};\n"
        f"  font-display: swap;\n"
        f'  src: url("/fonts/{target.name}") format("woff2");\n'
        f"  unicode-range: U+{low:04X}-U+{high:04X};\n"
        f"}}"
    )


def main() -> None:
    try:
        import fontTools  # noqa: F401
    except ImportError:
        sys.exit(
            "缺少 fonttools。请先运行：\n"
            "  .venv/bin/python -m pip install fonttools brotli\n"
            "（构建期工具，不是运行时依赖。）"
        )

    extracted = ensure_source()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    parts: list[str] = [
        "/* 由 scripts/fetch-cjk-font.py 生成，请勿手改。",
        "   源字体：思源黑体 Source Han Sans SC（SIL OFL 1.1）。",
        "",
        "   beautiful-ui 的 globals.css 把 --font-sans 指向 --font-inter，而该变量由",
        "   Next.js 的 next/font 注入。本项目没有该环节，变量未定义会导致整站静默",
        "   回落到系统字体，因此这里必须显式覆盖。思源黑体自带拉丁字形，",
        "   --font-sans 直接指向它即可覆盖中英混排。",
        "   --font-mono 使用系统等宽栈（系统字体不属于远程字体，符合约束）。",
        "",
        "   本文件是契约，进版本库；它对指向的 woff2 载荷不进版本库，",
        "   缺失时由 vite.app.config.mjs 的守卫直接报错，而不是静默无字体。 */",
        "",
        ":root {",
        '  --font-sans: "Source Han Sans SC", ui-sans-serif, system-ui, sans-serif;',
        '  --font-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;',
        '  --font-cjk: "Source Han Sans SC", ui-sans-serif, system-ui, sans-serif;',
        "}",
        "",
    ]
    for weight, name in WEIGHTS.items():
        source = find_otf(extracted, name)
        for low, high in slices():
            parts.append(build_face(weight, source, low, high))

    CSS_PATH.write_text("\n".join(parts) + "\n", encoding="utf-8")

    files = sorted(OUT_DIR.glob("*.woff2"))
    total = sum(f.stat().st_size for f in files)
    print(f"生成 {len(files)} 个分片，合计 {total / 1024 / 1024:.2f} MB")
    print(f"单字重平均 {total / len(WEIGHTS) / 1024 / 1024:.2f} MB")
    # 这是仓库外载荷的总体积，不是运行时下载量——unicode-range 保证只取用到的分片。
    if total > 36 * 1024 * 1024:
        sys.exit("分包总量超出 36 MB，请削减字重档位或扩大 SLICE_SIZE。")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: 加字体守卫**

字体不进 git 的代价是「新环境可能忘记获取」。**必须让缺失变成硬失败**，否则会静默产出无字体的站点——而 `next-design.spec.mjs` 是在 dev server 上跑的，静默缺失会让断言失去意义。

在 `frontend/vite.app.config.mjs` 中新增守卫插件并注册进 `plugins`：

```javascript
// 分包产物不进 git（约 30MB），因此缺失是预期会发生的状态。
// 但绝不能静默：dev 与 build 都必须报错，否则会产出无字体的站点，
// 而依赖计算样式的下一个测试会在缺失时给出假结果。
const requireCjkFonts = {
  name: "storyide-require-cjk-fonts",
  buildStart() {
    assertFontsPresent(this.error.bind(this));
  },
  configureServer() {
    assertFontsPresent((message) => {
      throw new Error(message);
    });
  },
};
```

同文件顶部加入实现：

```javascript
import { existsSync, readdirSync } from "node:fs";

function assertFontsPresent(fail) {
  const dir = resolve(root, "public", "fonts");
  const present =
    existsSync(dir) && readdirSync(dir).some((name) => name.endsWith(".woff2"));
  if (!present) {
    fail(
      "缺少思源黑体分包产物：frontend/public/fonts/ 下没有 .woff2。\n" +
        "该产物不进 git，请先运行：\n" +
        "  npm --prefix frontend run fonts:setup",
    );
  }
}
```

- [ ] **Step 4: 登记脚本**

在 `frontend/package.json` 的 `scripts` 中新增（不要改动已有脚本）：

```json
    "fonts:setup": "../.venv/bin/python scripts/fetch-cjk-font.py"
```

注意两点：

- 路径是 `../.venv/bin/python` 而不是 `.venv/bin/python`：npm 以 `frontend/` 为工作目录运行脚本，而虚拟环境在仓库根。写成 `.venv/...` 会去找 `frontend/.venv/`，不存在。
- 必须用 venv 里的解释器，因为需要 `fonttools`。这是构建期工具，不是运行时依赖。

- [ ] **Step 5: 引导并固定源字体哈希**

```bash
cd /Volumes/etx/coding/StoryIDE
.venv/bin/python -m pip install fonttools brotli
npm --prefix frontend run fonts:setup
```

Expected: 首次运行**必然失败**，并打印出 `SOURCE_SHA256 = "<哈希>"` 这一行。这是有意的两遍引导。

把打印出的哈希填回 `frontend/scripts/fetch-cjk-font.py` 的 `SOURCE_SHA256`，再次运行：

Run: `npm --prefix frontend run fonts:setup`
Expected: 输出形如 `生成 342 个分片，合计 X.XX MB`（约 342 = 七个区间按每片 256 码位细分约 114 片 × 3 字重），且 `frontend/src/design/fonts.css` 存在。

**把实测体积回填到设计文档 §12 第 4 项**，并在 Task 10 的阶段记录里登记同一数值。

- [ ] **Step 6: 接线**

在 `frontend/src/main.tsx` 中，`globals.css` 之后新增（顺序不可颠倒，`fonts.css` 要覆盖 `globals.css` 的 `--font-sans`）：

```tsx
import "@app/design/fonts.css";
```

在 `AppShell` 中加中文样本。**不要加内联 `font-family`**——它必须依赖从 `:root` 继承的 `--font-sans`，否则验证的是内联样式而不是全局接线：

```tsx
<p data-cjk-sample="true">
  汉字渲染检验：他抬起头，看见天边最后一抹余晖正在退去——「要不要走？」她问。
</p>
```

- [ ] **Step 7: 用计算样式验证全局接线**

肉眼比对会给出假阳性：只要样本自带内联字体，看起来就是对的，而全站其余文字可能仍是系统字体。必须验计算样式。

Run: `npm --prefix frontend run dev:app`，浏览器打开 `http://127.0.0.1:5174/app.html`，在 DevTools Console 执行：

```javascript
getComputedStyle(document.body).fontFamily;
```

Expected: 返回值以 `"Source Han Sans SC"` 开头。**若出现 `--font-inter` 或直接是系统字体栈，说明 `fonts.css` 没有覆盖成功或导入顺序错，必须修正后再继续。**

同时确认 Network 面板中**只有被文本实际覆盖的少数 woff2 分片被请求**，而非全部 342 个。若全部被请求，说明 `unicode-range` 未生效。

- [ ] **Step 8: 验证守卫真的会拦**

Run: `mv frontend/public/fonts /tmp/fonts-backup && npm --prefix frontend run build:app`
Expected: **构建失败**，报错文本指向 `npm --prefix frontend run fonts:setup`

Run: `mv /tmp/fonts-backup frontend/public/fonts && npm --prefix frontend run build:app`
Expected: 构建成功

- [ ] **Step 9: 提交**

```bash
git add .gitignore frontend/scripts/fetch-cjk-font.py frontend/src/design/fonts.css frontend/vite.app.config.mjs frontend/src/main.tsx frontend/src/shell/AppShell.tsx frontend/package.json
git commit -m "feat(app): 思源黑体按 unicode-range 分包并由脚本获取"
```

提交后确认 `git status --short` 里没有 `.woff2`：`git status --short | grep woff2 || echo "干净"`

---

### Task 5: 图标策略与第一个 beautiful-ui 原语

确立图标替换规则，并完整走通一次「复制 beautiful-ui 原语 → 替换付费图标 → 通过测试」的流程。后续计划照此办理。

**Files:**

- Create: `frontend/src/components/StatusPill.tsx`（来源：`/Volumes/etx/coding/beautiful-ui/components/atoms/StatusPill.tsx`）
- Create: `frontend/src/components/StatusPill.test.tsx`

**Interfaces:**

- Consumes: Task 3 的 Token 层
- Produces: `StatusPill` 组件；**图标替换规则**（见 Step 2），后续所有原语复制均遵循

- [ ] **Step 1: 确认源组件的真实 API**

```bash
sed -n '1,60p' /Volumes/etx/coding/beautiful-ui/components/atoms/StatusPill.tsx
```

真实契约（已核实，勿凭猜测）：

- **具名导出** `export function StatusPill`，不是 default export
- Props：`tone?: "green" | "orange" | "red" | "accent" | "neutral"`（默认 `neutral`）、`children: React.ReactNode`、`dot?: boolean`（默认 `true`）、`className?: string`
- 依赖 `class-variance-authority` 与 `@/lib/utils` 的 `cn`
- **该组件不引用任何图标**（图标替换是条件性步骤，见 Step 3）

- [ ] **Step 2: 写失败测试**

创建 `frontend/src/components/StatusPill.test.tsx`：

```tsx
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusPill } from "./StatusPill";

describe("StatusPill", () => {
  it("渲染子文本", () => {
    render(<StatusPill tone="green">已完成</StatusPill>);
    expect(screen.getByText("已完成")).toBeTruthy();
  });

  it("默认渲染状态点", () => {
    const { container } = render(<StatusPill tone="red">失败</StatusPill>);
    expect(container.querySelectorAll("span > span").length).toBe(1);
  });

  it("dot=false 时不渲染状态点", () => {
    const { container } = render(
      <StatusPill tone="neutral" dot={false}>
        未知
      </StatusPill>,
    );
    expect(container.querySelectorAll("span > span").length).toBe(0);
  });
});
```

- [ ] **Step 3: 复制原语并做适配**

```bash
mkdir -p frontend/src/components frontend/src/utils
cp /Volumes/etx/coding/beautiful-ui/components/atoms/StatusPill.tsx frontend/src/components/StatusPill.tsx
npm --prefix frontend install clsx tailwind-merge class-variance-authority iconoir-react
```

创建 `frontend/src/utils/cn.ts`：

```typescript
import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
```

对复制来的文件做两项固定适配，**每次复制原语都要做**：

1. **把 `@/lib/utils` 改为 `@app/utils/cn`**；
2. **移除 `"use client"` 指令**（Next.js 专用标记，Vite 下是无害字符串但会污染代码意图）。

**图标替换是条件性的**：仅当该原语引用了 `@central-icons-react/...` 时才需要替换为 `iconoir-react` 等价图标。付费库需 `CENTRAL_LICENSE_KEY` 且 `npm install` 时跑 license 校验，本项目不采用。**图标语义需人工确认，不得机械按名字替换。** StatusPill 未引用图标，本任务无替换动作。

- [ ] **Step 4: 运行测试确认通过**

Run: `npm --prefix frontend run test:unit:app`
Expected: **7 passed**（globals 3 + TokenProbe 1 + StatusPill 3）

- [ ] **Step 5: 确认没有残留付费图标引用**

Run: `grep -rn "@central-icons-react" frontend/src/ || echo "干净"`
Expected: 输出 `干净`

- [ ] **Step 6: 记录原语适配台账**

创建 `docs/implementation/beautiful-ui-adaptations.md`，逐条记录每次复制的适配动作：

**不要写在 `behavior-inventory.md` 里**——那个文件由 Task 6 的脚本整体覆盖生成，写进去会被抹掉。行为清单是机器生成的，适配台账是人维护的，两者生命周期不同。

```markdown
| 原语 | 来源 | 移除 use client | cn 路径改写 | 图标替换 |
| --- | --- | --- | --- | --- |
| StatusPill | atoms/StatusPill.tsx | 不需要（无该指令） | 已完成 | 无图标引用 |
```

后续每个计划复制原语时追加同一张表。**图标对照（`central-icons` 名 → `iconoir-react` 名）也记在这里**，避免同一语义在不同组件里用了不同图标。

- [ ] **Step 7: 提交**

```bash
git add frontend/src/components frontend/src/utils frontend/package.json frontend/package-lock.json docs/implementation/beautiful-ui-adaptations.md
git commit -m "feat(app): 引入 StatusPill 原语并确立原语适配流程"
```

---

### Task 6: 行为清单——从 Alpine 指令机械提取

行为清单是「严格对齐」的验收定义。本任务从 `index.html` 的 Alpine 指令生成清单骨架，**不使用人工回忆**。

**Files:**

- Create: `frontend/scripts/extract-alpine-inventory.mjs`
- Create: `docs/implementation/behavior-inventory.md`

**Interfaces:**

- Consumes: `frontend/index.html`（只读）
- Produces: `docs/implementation/behavior-inventory.md` 的机械提取部分，含每条的稳定 ID（`BI-<序号>`），后续任务与计划均按此 ID 引用

- [ ] **Step 1: 编写提取脚本**

创建 `frontend/scripts/extract-alpine-inventory.mjs`：

```javascript
// 从 index.html 的 Alpine 指令机械提取行为清单。
// 指令计数即是行为数量的下界：每个 @click 都是一个必须存在的行为，
// 每个 x-if 都是一个必须保留的分支。
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const html = readFileSync(resolve(frontendRoot, "index.html"), "utf8");
const lines = html.split("\n");

// 覆盖设计文档 §9.1 列出的全部契约类别。x-text（展示契约）与 x-show 曾经被漏掉，
// 而 x-text 是其中数量最大的一类。
const PATTERNS = [
  { directive: "@click", kind: "动作", label: "点击" },
  { directive: "@keydown", kind: "键盘", label: "键盘" },
  { directive: "@submit", kind: "动作", label: "提交" },
  { directive: "@change", kind: "表单", label: "变更" },
  { directive: "x-model", kind: "表单", label: "双向绑定" },
  { directive: "x-if", kind: "分支", label: "条件渲染" },
  { directive: "x-for", kind: "列表", label: "循环渲染" },
  { directive: "x-show", kind: "显隐", label: "显示切换" },
  { directive: "x-text", kind: "展示", label: "文本绑定" },
  { directive: "x-bind", kind: "展示", label: "属性绑定" },
  { directive: ":class", kind: "展示", label: "类名绑定" },
];

// <style> 块内也有 @media / @keyframes。按行区间排除，避免被误当成 Alpine 事件；
// 不直接删除块内容——那会让后续所有行号整体偏移。
const styleRanges = [];
{
  const re = /<style[\s\S]*?<\/style>/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    const start = html.slice(0, m.index).split("\n").length;
    styleRanges.push([start, start + m[0].split("\n").length - 1]);
  }
}
const inStyle = (lineNo) => styleRanges.some(([a, b]) => lineNo >= a && lineNo <= b);

// 事件是行为的入口，x-* 是行为指令，两者全量展开。
// 手挑的 PATTERNS 只覆盖 11 类，会漏掉 @compositionstart/@compositionend（输入法合成，
// 中文写作的核心行为）、@paste/@drop（编辑器粘贴与拖放）、@pointer*（白板绘制）、
// @input/@scroll/@blur 等。
//
// 顺序很关键：先用 PATTERNS 生成既有 11 类，保住 BI-0001..BI-1957 的既有编号
// （Task 7 的契约文件已按这些 ID 引用）；再把新发现的名字按字典序追加在后面。
const known = new Set(PATTERNS.map((entry) => entry.directive));
const discovered = new Map();
lines.forEach((text, index) => {
  if (inStyle(index + 1)) return;
  // 名字有两种后缀，缺一不可：
  //   1) 冒号参数链——它是指令名本身的一部分，必须并入 directive：
  //      `x-transition:enter`、`x-bind:class`、`x-on:click`、`@custom:event`。
  //      漏掉它会让整类行为静默消失：index.html 里 x-transition 的 6 种冒号形态共 69 处，
  //      此前只认出裸的 1 处，表格却把它显示成「1 条 / 1 次」，把漏统计伪装成统计结果。
  //   2) 点修饰符链——`@click.stop`、`@keydown.enter.prevent`、`x-model.number`，
  //      不改变名字，只需在终止符前吞掉。
  for (const m of text.matchAll(/(^|[\s"'])@([a-z][a-z0-9-]*)((?::[a-z][a-z0-9-]*)*)(\.[A-Za-z0-9_.-]+)?(?==|[\s>/]|$)/g)) {
    const directive = `@${m[2]}${m[3]}`;
    if (!known.has(directive)) discovered.set(directive, { kind: "动作", label: "事件" });
  }
  for (const m of text.matchAll(/(^|[\s"'])x-([a-z][a-z0-9-]*)((?::[a-z][a-z0-9-]*)*)(\.[A-Za-z0-9_.-]+)?(?==|[\s>/]|$)/g)) {
    const directive = `x-${m[2]}${m[3]}`;
    if (!known.has(directive)) discovered.set(directive, { kind: "指令", label: "指令" });
  }
});
const ALL_PATTERNS = [
  ...PATTERNS,
  ...[...discovered.entries()]
    .map(([directive, meta]) => ({ directive, ...meta }))
    .sort((a, b) => a.directive.localeCompare(b.directive)),
];

// 片段必须包含它自己记录的那条指令。直接截前 160 字，长行上会把指令截到窗外，
// 于是「指令」列在片段里查无此字——那等于把一行行为的证据截掉一半（最坏的一例是
// 一行标 `@click`、片段却停在 `:disabled="storyDeleteBu…`）。
// 规则：首次命中已落在旧的 160 字前缀内时保持旧口径（避免整表无谓抖动）；
// 否则以命中位置为中心向两侧各开 60 字，被裁掉的一端补省略号。确定性：只看命中位置。
const EXCERPT_WIDTH = 160;
const EXCERPT_CONTEXT = 60;
const excerptAround = (text, match) => {
  const body = text.trim();
  const indent = text.length - text.trimStart().length; // 缩进长度，用于把命中位置换算到 body 坐标
  const index = Math.max(0, match.index - indent);
  if (index + match[0].length <= EXCERPT_WIDTH) {
    return body.slice(0, EXCERPT_WIDTH).replaceAll("|", "\\|");
  }
  const from = Math.max(0, index - EXCERPT_CONTEXT);
  const to = Math.min(body.length, index + match[0].length + EXCERPT_CONTEXT);
  const window = `${from > 0 ? "…" : ""}${body.slice(from, to)}${to < body.length ? "…" : ""}`;
  return window.replaceAll("|", "\\|");
};

const rows = [];
let seq = 0;
for (const { directive, kind, label } of ALL_PATTERNS) {
  // 转义正则元字符，`:class` 需按字面匹配
  const escaped = directive.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // 前缀要求行首、空白或引号，避免 x-if 误匹配 x-if-anything、:class 误匹配 x-bind:class；
  // 指令名后可跟 Alpine 修饰符链（`@click.stop`、`@keydown.enter.prevent`、`x-model.number`）。
  // 漏掉修饰符链会静默清零整类行为：@submit 全部写作 @submit.prevent，@keydown 几乎全带 .enter/.escape。
  // 用 g 标志统计同一行内的出现次数：设计文档的口径是「处」，不是「行」。
  const regex = new RegExp(
    `(^|[\\s"'])${escaped}(\\.[A-Za-z0-9_.]+)?(?==|[\\s>/]|$)`,
    "g",
  );
  lines.forEach((text, index) => {
    if (inStyle(index + 1)) return;
    const matches = [...text.matchAll(regex)];
    if (matches.length === 0) return;
    seq += 1;
    rows.push({
      id: `BI-${String(seq).padStart(4, "0")}`,
      kind,
      label,
      directive,
      line: index + 1,
      occurrences: matches.length,
      excerpt: excerptAround(text, matches[0]),
    });
  });
}

// `:` 属性绑定只做汇总，不逐条展开。表内多数（`:class`、`:style`、`:title`、`:aria-*` 等）
// 是从同一状态派生的展示投影，源头状态已在事件与 x-* 里被记录；
// 但 `:disabled` 与 `:readonly` 例外——它们**门控交互**（决定某个操作此刻能否触发），
// 不是展示投影。整张汇总表对它们同样完整，只是不能用「展示投影」一句话概括全部绑定。
// 汇总仍给出，使缺口可见而非静默。
const bindingCounts = {};
lines.forEach((text, index) => {
  if (inStyle(index + 1)) return;
  for (const m of text.matchAll(/(^|[\s"']):([a-z][a-z0-9-]*)(?==)/g)) {
    const binding = `:${m[2]}`;
    bindingCounts[binding] = (bindingCounts[binding] ?? 0) + 1;
  }
});

const counts = {};
const occurrencesByDirective = {};
for (const row of rows) {
  counts[row.directive] = (counts[row.directive] ?? 0) + 1;
  occurrencesByDirective[row.directive] =
    (occurrencesByDirective[row.directive] ?? 0) + row.occurrences;
}
const totalOccurrences = Object.values(occurrencesByDirective).reduce((a, b) => a + b, 0);

const header = [
  "# StoryIDE 行为清单（机械提取部分）",
  "",
  "**本文件由 `frontend/scripts/extract-alpine-inventory.mjs` 生成，重跑会整份覆盖。**",
  "不要手工编辑。人工维护的语义契约写在 `docs/implementation/behavior-contracts.md`，",
  "按本文件的 `BI-` ID 引用；两份文件共同构成「严格对齐」的验收定义。",
  "",
  "本期提取来源：**仅** `frontend/index.html` 的 Alpine 指令。",
  "",
  "下列两个来源不在本文件的提取范围（本文件只收 `index.html` 的 Alpine 指令），",
  "已由 Task 7 翻译成语义契约、补进 `behavior-contracts.md`，并按 `BI-` ID 回指本文件：",
  "",
  "- `tests/test_story_ui.py` 的 301 条断言 —— 已收入 `behavior-contracts.md`",
  "- `frontend/app.js` 中被模板引用的 306 个方法 —— 已收入 `behavior-contracts.md`（§6）",
  "",
  "在本文件里找不到某个行为，不等于它不存在——不要据此认为验收定义已完整。",
  "",
  "每条格式：`ID | 类型 | 指令 | 行号 | 出现次数 | 片段`（6 列；契约与状态不在此文件）",
  "",
  "## 提取统计",
  "",
  "「条目」是可逐条执行的清单行数；「出现次数」是设计文档 §9.1 使用的口径。",
  "两者不同是因为同一行 HTML 上可能出现多次同一指令。",
  "",
  "| 指令 | 条目数 | 出现次数 |",
  "| --- | --- | --- |",
  // 按 ALL_PATTERNS 顺序输出，使计数为 0 的类别也留在表里（缺失本身就是信息）
  ...ALL_PATTERNS.map(
    ({ directive: d }) =>
      `| \`${d}\` | ${counts[d] ?? 0} | ${occurrencesByDirective[d] ?? 0} |`,
  ),
  "",
  `合计：**${rows.length}** 条 / **${totalOccurrences}** 次出现`,
  "",
  "## `:` 属性绑定汇总（不逐条展开）",
  "",
  "属性绑定只做汇总、不逐条成行。表内多数（`:class`、`:style`、`:title`、`:aria-*` 等）",
  "是从同一状态派生的展示投影，源头状态已在上面的事件与 x-* 指令里记录。",
  "但 `:disabled` 与 `:readonly` **不是**展示投影——它们门控交互，决定某个操作此刻能否触发；",
  "汇总对它们同样完整（种类与计数俱在），只是不能用「展示投影」一个理由概括整张表。",
  "此处列出是为了让缺口可见——本表为空才说明真的没有绑定。",
  "",
  "| 绑定 | 出现次数 |",
  "| --- | --- |",
  ...Object.entries(bindingCounts)
    .sort((a, b) => b[1] - a[1])
    .map(([name, n]) => `| \`${name}\` | ${n} |`),
  "",
  `绑定合计：**${Object.keys(bindingCounts).length}** 种 / **${Object.values(bindingCounts).reduce((a, b) => a + b, 0)}** 处`,
  "",
  "## 清单",
  "",
  "| ID | 类型 | 指令 | 行号 | 出现次数 | 片段 |",
  "| --- | --- | --- | --- | --- | --- |",
  ...rows.map(
    (r) =>
      `| ${r.id} | ${r.kind} | \`${r.directive}\` | ${r.line} | ${r.occurrences} | \`${r.excerpt}\` |`,
  ),
  "",
];

writeFileSync(
  resolve(frontendRoot, "..", "docs", "implementation", "behavior-inventory.md"),
  header.join("\n"),
  "utf8",
);
console.log(`提取 ${rows.length} 条（${totalOccurrences} 次出现）`);
console.log(
  ALL_PATTERNS.map(({ directive: d }) => `${d}=${occurrencesByDirective[d] ?? 0}`).join(" "),
);
console.log(
  `属性绑定汇总：${Object.keys(bindingCounts).length} 种 / ${Object.values(bindingCounts).reduce((a, b) => a + b, 0)} 处`,
);
```

- [ ] **Step 2: 运行提取**

Run: `node frontend/scripts/extract-alpine-inventory.mjs`

Expected：**既有 11 类的出现次数**与设计文档 §9.1 的实测值一致——`@click` 291、`x-show` 224、`x-model` 123、`x-if` 111、`x-for` 80、`x-text` 1045、`@keydown` 36、`@submit` 24、`@change` 19、`:class` 72、`x-bind` 0。对照的是**出现次数**而非条目数：文档的口径是「处」。

**这 11 类的 `BI-0001`–`BI-1957` 编号必须与本任务首次生成时完全一致**——Task 7 的契约文件已按这些 ID 引用。新发现的类别只能追加在它们之后。若既有编号发生位移，说明新代码打乱了顺序，必须先修好再继续。

Expected：新增事件类至少包含 `@compositionstart`、`@compositionend`（输入法合成）、`@paste`、`@drop`、`@pointerdown`、`@input`、`@scroll`、`@blur`、`@mouseenter`、`@mouseleave`；新增 `x-*` 类至少包含 `x-html`、`x-init`、`x-ref`、`x-effect`、`x-cloak`。

Expected：**冒号参数链必须被发现**。只认点修饰符链（`(\.[A-Za-z0-9_.-]+)?`）会把 `x-transition:enter` 整类丢掉——它连名字都匹配不上，表里只剩裸 `x-transition | 1 | 1`，把漏统计显示成统计结果。必须能看到 6 种形态、合计 69 处（每次各占不同行，故条目数=出现次数）：`x-transition:enter` 18、`x-transition:enter-start` 18、`x-transition:enter-end` 18、`x-transition:leave` 5、`x-transition:leave-start` 5、`x-transition:leave-end` 5；裸 `x-transition | 1 | 1` 仍在。缺失即说明发现正则少了 `(?::[a-z][a-z0-9-]*)*` 这一段。

Expected：`<style>` 块内的 CSS at-rule **不得**出现在事件类里——`@media`、`@keyframes` 出现即说明行区间排除失效。

Expected：文末的 `:` 绑定汇总表非空（45 种 / 691 处量级）。

Expected：**每条清单行的「片段」列必须含它自己的「指令」列的值**。片段是围绕命中指令开的窗（命中已落在 160 字前缀内时保持前缀口径，否则以命中位置为中心向两侧各开 60 字并加省略号）。直接截 160 字前缀会让长行上的指令整个掉出窗外——最坏的一例是一行标 `@click`、片段却停在 `:disabled="storyDeleteBu…`。逐行校验的失败数必须为 **0**。

Expected：当次实测总量为 **2187 条 / 2255 次出现**，`:` 绑定汇总 **45 种 / 691 处**。

若既有 11 类中任一类别差异超过 10%，说明正则漏匹配或误匹配（例如 `x-if` 被 `x-if-anything` 干扰、`:class` 被 `x-bind:class` 干扰），**必须先修正再继续**——这份清单是后续所有任务的验收定义。

完成后**回报 `BI-0001` 与 `BI-1957` 两行内容未变**（它们是既有编号未位移的证据）。

- [ ] **Step 3: 核对提取完整性**

Run: `grep -c '| \`@click\` |' docs/implementation/behavior-inventory.md`
Expected: 数量与脚本输出的 `@click` 计数一致。

- [ ] **Step 4: 提交**

```bash
git add frontend/scripts/extract-alpine-inventory.mjs docs/implementation/behavior-inventory.md
git commit -m "docs: 从 Alpine 指令机械提取行为清单骨架"
```

---

### Task 7: 行为清单——从 UI 测试断言补全

`tests/test_story_ui.py` 的 301 条断言测试价值即将归零（它断言的是 `index.html` 中存在 `@click=` / `x-model=` 字面量），但它是一份**人工写下的行为清单**。本任务把断言翻译成行为条目后，该文件才可删除。

**Files:**

- Create: `frontend/scripts/extract-ui-test-inventory.mjs`
- Create: `docs/implementation/behavior-contracts.md`

**Interfaces:**

- Consumes: Task 6 的清单文件与 `BI-` ID 体系
- Produces: `docs/implementation/behavior-contracts.md`（人工维护的语义契约，按 `BI-` ID 引用生成物）；`tests/test_story_ui.py` 的删除许可（本计划不删，留待计划 9）

- [ ] **Step 1: 编写断言提取脚本**

创建 `frontend/scripts/extract-ui-test-inventory.mjs`：

```javascript
// 从 tests/test_story_ui.py 提取断言中的行为线索。
// 该文件的测试价值在重写后归零，但其断言是一份人工整理过的行为清单，
// 先榨取再删除。
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const source = readFileSync(resolve(repoRoot, "tests", "test_story_ui.py"), "utf8");

// 旧版这里是五个手挑的正则，只认 `@[a-z]+="`、`x-model="`、`x-for="`、`id="` 与
// `querySelector*('...')`。手挑清单的失效方式与 extract-alpine-inventory.mjs 完全相同：
//   - `@[a-z]+="` 要求名字后紧跟 `="`，于是**修饰符链**整类漏掉——
//     `@submit.prevent="saveStoryModelSettings()"` 这四条断言一条线索都产不出；
//   - `x-show=`、`x-text=`、`x-if=`、`:prop=` 没有任何信号，断言的指令字面量落在五类之外。
// 因此改为「发现」而不是「列举」：扫描断言里出现的**全部** `@事件`、`x-*` 指令与 `:prop`
// 属性绑定。名字允许两类后缀，与 extract-alpine-inventory.mjs 同一套锚定规则：
//   1) 冒号参数链（`x-transition:enter`、`x-bind:class`）——它是指令名的一部分；
//   2) 点修饰符链（`@submit.prevent`、`x-model.number`）——不改变名字，在 `=` 前吞掉。
// 前缀必须是行首/空白/引号，避免 `x-if-anything`、`x-bind:class` 这类边界误匹配。
// 这里要求名字后必须跟 `="`：断言的是属性字面量，无值写法（`<div @click.stop>`）不会出现在
// 断言里，而放宽到「空白/行尾」会把 `@media (max-width: 900px)` 当成事件收进来。
// 线索取属性的**值**（与旧版口径一致，旧版取的就是 `match[1]`），这样输出仍是旧的超集。
const ALPINE_ATTRIBUTE =
  /(^|[\s"'])(@[a-z][a-z0-9-]*(?::[a-z][a-z0-9-]*)*(?:\.[A-Za-z0-9_.-]+)*|x-[a-z][a-z0-9-]*(?::[a-z][a-z0-9-]*)*(?:\.[A-Za-z0-9_.-]+)*|:[a-z][a-z0-9-]*)="([^"]*)"/g;

// 非 Alpine 指令、但同为断言对象的两类，保留旧口径（生成物不提取 `id=`，契约文件按新增条目处理）。
const OTHER_SIGNALS = [
  { name: "DOM id", regex: /id="([^"]+)"/g },
  { name: "查询选择器", regex: /querySelectorAll?\('([^']+)'\)/g },
];

const found = new Map();
for (const match of source.matchAll(ALPINE_ATTRIBUTE)) {
  const value = match[3];
  if (!found.has(value)) found.set(value, new Set());
  found.get(value).add(match[2]);
}
for (const { name, regex } of OTHER_SIGNALS) {
  for (const match of source.matchAll(regex)) {
    const value = match[1];
    if (!found.has(value)) found.set(value, new Set());
    found.get(value).add(name);
  }
}

const sorted = [...found.entries()].sort((a, b) => a[0].localeCompare(b[0]));
console.log(`从 tests/test_story_ui.py 提取 ${sorted.length} 条行为线索\n`);
for (const [value, signals] of sorted) {
  console.log(`- \`${value}\` —— ${[...signals].join("、")}`);
}
console.log("\n把以上条目逐条写进 docs/implementation/behavior-contracts.md：");
console.log("能对应到既有 BI 行的，按该 ID 记录语义契约；对不上的在契约文件里新增条目。");
console.log("不要写进 behavior-inventory.md——该文件由脚本整份覆盖生成。");
```

- [ ] **Step 2: 运行提取**

Run: `node frontend/scripts/extract-ui-test-inventory.mjs > /tmp/ui-test-inventory.txt && head -40 /tmp/ui-test-inventory.txt`
Expected: 输出 **99 条行为线索**。脚本改为「发现全部 `@事件`、`x-*` 指令与 `:prop` 属性绑定」后，四条 `@submit.prevent="saveStory…Settings()"` 断言必须都能产出线索（`@submit` 全写作 `@submit.prevent`，旧正则要求名字后紧跟 `="`，会一条都匹配不到）；`x-show=`、`x-text=`、`:aria-label=` 等此前没有信号的类别也必须有输出。结果必须是旧版 85 条线索的**严格超集**：逐条比对，旧线索一条都不能少。

- [ ] **Step 3: 逐条并入清单**

创建 `docs/implementation/behavior-contracts.md`，把 `/tmp/ui-test-inventory.txt` 的条目写进去。

**不要写进 `behavior-inventory.md`**——那个文件由脚本整份覆盖生成，写进去会被抹掉。两份文件的分工：生成物放机械可再生的指令清单，本文件放人工从断言翻译来的语义契约，按生成物的 `BI-` ID 互相引用。

- 能在 `behavior-inventory.md` 里找到对应 `BI-` 行的，在契约文件里按该 ID 记录其语义契约；
- 找不到的，在契约文件里新增条目，并注明来源为 `test_story_ui.py`（不要往生成物里加行）。

契约文件**只增不减**，直到对应行为被新实现覆盖并验收。

- [ ] **Step 4: 补全 app.js 视图层方法**

`index.html` 引用了 `app.js` 中 306 个方法。用以下命令列出，并逐条确认清单里有对应行为：

Run: `grep -oE '"[a-zA-Z][a-zA-Z0-9]*\(' frontend/index.html | tr -d '("' | sort -u | head -50`
Expected: 方法名列表（唯一方法名共 306 个）。抽样 20 个确认能在生成物或契约文件中找到对应条目；对不上的在契约文件里新增条目，**不要往生成物里加行**。

- [ ] **Step 5: 提交**

```bash
git add frontend/scripts/extract-ui-test-inventory.mjs docs/implementation/behavior-contracts.md
git commit -m "docs: 从 UI 测试断言补全行为清单契约"
```

---

### Task 8: oracle 对照工具

建立「比请求序列、不比像素」的差分工具。这是「风格重做、行为对齐」约束下唯一客观的对照手段。

**Files:**

- Create: `frontend/browser-tests/helpers/request-trace.mjs`
- Create: `frontend/browser-tests/helpers/request-trace.test.mjs`

**Interfaces:**

- Consumes: Task 2 的 `legacy` / `next` 两个 project
- Produces: `recordRequestTrace(page, action)`、`diffTraces(a, b)`（集合语义）与 `diffTracesOrdered(a, b)`（序列语义，含顺序与次数），供后续计划的每个行为切片使用

**测试必须覆盖真正的捕获函数。** `recordRequestTrace` 是唯一在页面上下文中实际干活的部分，必须有会因它损坏而失败的用例（例如断言一次真实 fetch 被记录成 `{GET, /api/…}`）；只断言「返回的是数组」是同义反复，等于没有测试。同时 `diffTraces` 必须有用例断言**非空**的 `onlyInLegacy`——「旧版调用了而新版没有」正是本迁移最需要检出的回归方向。

- [ ] **Step 1: 写失败测试**

创建 `frontend/browser-tests/helpers/request-trace.test.mjs`。

**以下片段是验收下限，不是完整清单**——仓库里已落地的 `request-trace.test.mjs`（10 个用例）是权威版本。这段之所以重写，是因为初版写的三个用例里有两个是空洞的：一个把**同一个数组引用**传给两侧（必然相等），另一个只断言 `Array.isArray(trace)`（恒真）。两者在工具彻底损坏时依然会通过。

```javascript
import { expect, test } from "@playwright/test";
import {
  diffTraces,
  diffTracesOrdered,
  normalizeUrl,
  recordRequestTrace,
} from "./request-trace.mjs";

test("normalizeUrl 去掉 scheme/host/port，但保留查询串", () => {
  expect(normalizeUrl("http://127.0.0.1:4173/api/notes/a.md")).toBe("/api/notes/a.md");
  expect(normalizeUrl("http://127.0.0.1:5174/api/notes/a.md")).toBe("/api/notes/a.md");
});

test("查询串参与比对——否则「请求了错误项目」会被判成零差异", () => {
  const legacy = [{ method: "GET", path: "/api/story/chapters?project_id=a" }];
  const next = [{ method: "GET", path: "/api/story/chapters?project_id=b" }];
  const diff = diffTraces(legacy, next);
  expect(diff.onlyInLegacy).toHaveLength(1);
  expect(diff.onlyInNext).toHaveLength(1);
});

test("diffTraces 报出旧版有而新版没有的调用", () => {
  // 两个入参必须是**不同**的对象；传同一个引用会让断言必然成立
  const legacy = [{ method: "GET", path: "/api/story/chapters" }];
  const next = [];
  expect(diffTraces(legacy, next).onlyInLegacy).toEqual([
    { method: "GET", path: "/api/story/chapters" },
  ]);
});

test("diffTracesOrdered 能抓到集合语义漏掉的重复请求", () => {
  const once = [{ method: "GET", path: "/api/notes" }];
  const twice = [
    { method: "GET", path: "/api/notes" },
    { method: "GET", path: "/api/notes" },
  ];
  expect(diffTraces(once, twice).onlyInLegacy).toEqual([]); // 集合语义：看不见
  expect(diffTracesOrdered(once, twice).length).toBeGreaterThan(0); // 序列语义：看得见
});

test("recordRequestTrace 真的记录下页面上发出的请求", async ({ page }) => {
  const trace = await recordRequestTrace(page, async () => {
    await page.goto("/app.html");
    await page.evaluate(() => fetch("/api/__trace_probe__").catch(() => {}));
  });
  expect(trace).toContainEqual({ method: "GET", path: "/api/__trace_probe__" });
});
```

- [ ] **Step 2: 运行测试确认失败**

Run: `npm --prefix frontend run test:browser:app -- helper --project=next --reporter=line`
Expected: FAIL，报 `request-trace.mjs` 不存在

- [ ] **Step 3: 实现对照工具**

创建 `frontend/browser-tests/helpers/request-trace.mjs`：

```javascript
// oracle 对照：记录一个操作序列产生的 API 请求，并在新旧两版之间比对。
//
// 为什么不比 DOM：本项目「风格重做、行为对齐」，视觉差异是预期内的。
// 请求序列与落库状态才是行为契约的客观载体。

/**
 * 去掉 scheme/host/port，保留路径**与查询串**，使两版（不同端口）可比。
 *
 * 查询串必须保留：本项目几乎每个列表接口都把作用域放在 query 里
 * （`/api/story/chapters?project_id=…`、`/api/folders?project_id=…` 等）。
 * 只留下 pathname 会让「请求了错误项目」与「请求了正确项目」产生**完全相同**
 * 的 trace，diffTraces 于是报零差异——一个会漏报的 oracle 比没有 oracle 更糟，
 * 因为后续任务会把「零差异」当成通过的证据。项目隔离是本设计的首要不变量。
 */
export function normalizeUrl(rawUrl) {
  const url = new URL(rawUrl);
  return url.pathname + url.search;
}

/**
 * 执行 action 并记录期间所有 /api 请求。
 * @param {import("@playwright/test").Page} page
 * @param {() => Promise<void>} action
 * @returns {Promise<Array<{method: string, path: string}>>}
 */
export async function recordRequestTrace(page, action) {
  const trace = [];
  const listener = (request) => {
    const url = request.url();
    if (!url.includes("/api/")) return;
    trace.push({ method: request.method(), path: normalizeUrl(url) });
  };
  page.on("request", listener);
  try {
    await action();
  } finally {
    page.off("request", listener);
  }
  return trace;
}

/**
 * 比对两条请求序列。
 * @param {Array<{method: string, path: string}>} legacy
 * @param {Array<{method: string, path: string}>} next
 */
export function diffTraces(legacy, next) {
  const key = (entry) => `${entry.method} ${entry.path}`;
  const legacyKeys = new Set(legacy.map(key));
  const nextKeys = new Set(next.map(key));
  return {
    onlyInLegacy: legacy.filter((entry) => !nextKeys.has(key(entry))),
    onlyInNext: next.filter((entry) => !legacyKeys.has(key(entry))),
  };
}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `npm --prefix frontend run test:browser:app -- request-trace --project=next --reporter=line`
Expected: 10 passed

- [ ] **Step 5: 确认整套 next 项目仍然绿**

Run: `npm --prefix frontend run test:browser:app -- --project=next --reporter=line`
Expected: **13 passed**（helper 10 + next-design 1 + next-shell 2）

**不要往 `next-shell.spec.mjs` 里加「启动时记录的请求序列可被比对」这类用例。** 初版确实加了，断言是 `expect(Array.isArray(trace)).toBe(true)`——**它恒真**，工具彻底损坏时照样通过；注释还写着「这本身是有效断言」，属于自证其说。它在复审中被删除，而非改写，因为真实页面上的捕获已由 Step 1 的 `recordRequestTrace` 用例覆盖（那个用例断言了一次真实 fetch 被记录成具体条目，会因捕获损坏而失败）。

若日后确要在此文件加同类用例，必须断言**具体内容**，例如：

```javascript
// 断言具体的负向事实，而不是「它是个数组」
expect(trace.some((entry) => entry.path.startsWith("/api/"))).toBe(false);
```

- [ ] **Step 6: 提交**

```bash
git add frontend/browser-tests/helpers
git commit -m "test(app): 新增基于请求序列的 oracle 对照工具"
```

---

### Task 9: 三条硬纪律的静态检查

把设计文档 §8.5 的三条硬纪律变成机器强制的门禁，而不是靠人记住。评审确认的缺陷几乎全部源于这些纪律被违反。

**Files:**

- Create: `frontend/scripts/check-discipline.mjs`
- Create: `frontend/scripts/check-discipline.test.mjs`
- Modify: `frontend/package.json`

**Interfaces:**

- Consumes: `frontend/src/**`（被检查）
- Produces: npm script `check:discipline`，非零退出码表示违反

- [ ] **Step 1: 写失败测试**

创建 `frontend/scripts/check-discipline.test.mjs`：

```javascript
import { test } from "node:test";
import assert from "node:assert/strict";
import { findViolations } from "./check-discipline.mjs";

test("检出 MutationObserver 删除旧 DOM", () => {
  const source = `new MutationObserver(() => { document.querySelector("#x")?.remove(); });`;
  const found = findViolations("a.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /MutationObserver/);
});

test("检出 setInterval 驱动的状态广播", () => {
  const source = `setInterval(() => { emit(snapshot()); }, 160);`;
  const found = findViolations("a.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /定时器/);
});

test("检出 service 层直接调用 fetch", () => {
  const source = `export async function list() { return fetch("/api/notes"); }`;
  const found = findViolations("services/notes.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /api-client/);
});

test("允许 service 层通过 api-client 访问网络", () => {
  const source = `import { api } from "@app/services/api-client";
export async function list() { return api.get("/api/notes"); }`;
  assert.deepEqual(findViolations("services/notes.ts", source), []);
});

test("干净组件不报错", () => {
  const source = `export default function A() { return <div>ok</div>; }`;
  assert.deepEqual(findViolations("components/A.tsx", source), []);
});

test("检出未列入选用清单的 react-bits 组件", () => {
  const source = `export default function Ballpit() { return <canvas />; }`;
  const found = findViolations("components/react-bits/Ballpit.tsx", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /选用清单/);
});

test("选用清单内的 react-bits 组件通过", () => {
  const source = `export default function DotField() { return <canvas />; }`;
  assert.deepEqual(findViolations("components/react-bits/DotField.tsx", source), []);
});
```

- [ ] **Step 2: 运行测试确认失败**

Run: `node --test frontend/scripts/check-discipline.test.mjs`
Expected: FAIL，报 `check-discipline.mjs` 不存在

- [ ] **Step 3: 实现检查脚本**

创建 `frontend/scripts/check-discipline.mjs`：

```javascript
#!/usr/bin/env node
// 三条硬纪律的静态检查（设计文档 §8.5）。
// 评审确认的缺陷几乎全部源于这些纪律被违反，因此机器强制，不靠人记住。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { extname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const SRC = resolve(frontendRoot, "src");

const RULES = [
  {
    rule: "硬纪律 1：禁止 MutationObserver 删除旧 DOM",
    test: (source) => /new\s+MutationObserver/.test(source),
  },
  {
    rule: "硬纪律 2：禁止定时器驱动的状态广播",
    test: (source) => /setInterval\s*\(/.test(source),
  },
];

const SERVICE_RULE = {
  rule: "services 层必须经 api-client 访问网络，不得直接调用 fetch",
  test: (source) => /(^|[^.\w])fetch\s*\(/.test(source),
};

// 设计文档 §7.6：react-bits 组件只能从选用清单导入，以静态检查强制。
// 复制来的组件统一放在 components/react-bits/，因此按目录内文件名比对白名单。
const REACT_BITS_ALLOWLIST = new Set([
  // TextAnimations
  "CountUp", "BlurText", "ShinyText", "GradientText", "RotatingText",
  // Components
  "AnimatedList", "Folder", "Stepper", "SpotlightCard", "BorderGlow",
  // Micro
  "SlideCommit", "HoldButton", "SwipeToast", "WarmTooltip", "StatusMark",
  // Backgrounds（仅 7 个零重依赖组件中的 4 个，且须 React.lazy 加载）
  "DotField", "ShapeGrid", "Waves", "ShapeWaves",
]);

/**
 * @param {string} filePath 相对 frontend/ 的路径，用于判定适用范围
 * @param {string} source
 * @returns {Array<{file: string, rule: string}>}
 */
export function findViolations(filePath, source) {
  const found = [];
  // 检查脚本自身的测试夹具会包含被禁模式，必须排除。
  if (filePath.includes(".test.")) return found;
  for (const { rule, test } of RULES) {
    if (test(source)) found.push({ file: filePath, rule });
  }
  if (filePath.startsWith("services/") && SERVICE_RULE.test(source)) {
    found.push({ file: filePath, rule: SERVICE_RULE.rule });
  }
  if (filePath.startsWith("components/react-bits/")) {
    const name = (filePath.split("/").pop() ?? "").replace(/\.tsx?$/, "");
    if (!REACT_BITS_ALLOWLIST.has(name)) {
      found.push({
        file: filePath,
        rule: `设计文档 §7.6：react-bits 组件 ${name} 不在选用清单内`,
      });
    }
  }
  return found;
}

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = resolve(dir, name);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if ([".ts", ".tsx"].includes(extname(name))) out.push(full);
  }
  return out;
}

function main() {
  const violations = [];
  for (const file of walk(SRC)) {
    const rel = relative(SRC, file);
    violations.push(...findViolations(rel, readFileSync(file, "utf8")));
  }
  if (violations.length === 0) {
    console.log("三条硬纪律检查通过");
    return;
  }
  for (const { file, rule } of violations) console.error(`src/${file}: ${rule}`);
  console.error(`\n共 ${violations.length} 处违规`);
  process.exitCode = 1;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
```

- [ ] **Step 4: 运行测试确认通过**

Run: `node --test frontend/scripts/check-discipline.test.mjs`
Expected: 7 passed

- [ ] **Step 5: 登记门禁脚本并运行全量检查**

在 `frontend/package.json` 的 `scripts` 中新增（不要改动已有脚本）：

```json
    "check:discipline": "node scripts/check-discipline.mjs",
    "test:scripts": "node --test scripts/*.test.mjs"
```

Run: `npm --prefix frontend run check:discipline`
Expected: `三条硬纪律检查通过`。若报违规，说明 `src/` 下已有代码违反纪律，必须先修正，**不得通过放宽规则来让它通过**。

- [ ] **Step 6: 提交**

```bash
git add frontend/scripts/check-discipline.mjs frontend/scripts/check-discipline.test.mjs frontend/package.json
git commit -m "test(app): 三条硬纪律静态检查纳入门禁"
```

---

### Task 10: 门禁整合与阶段记录

把本计划新增的所有门禁串成一条命令，并记录阶段产出，供后续计划使用。

**Files:**

- Modify: `frontend/package.json`
- Create: `docs/implementation/react-rewrite-plan-1.md`

**Interfaces:**

- Consumes: 本计划全部产出
- Produces: `npm --prefix frontend run gate:app` 单一门禁命令；阶段记录文档

- [ ] **Step 1: 登记聚合门禁**

在 `frontend/package.json` 的 `scripts` 中新增：

```json
    "gate:app": "npm run typecheck:app && npm run test:unit:app && npm run test:scripts && npm run check:discipline && npm run build:app"
```

- [ ] **Step 2: 运行聚合门禁**

Run: `npm --prefix frontend run gate:app`
Expected: 全部通过，退出码 0

- [ ] **Step 3: 确认旧版门禁未被破坏**

Run: `npm --prefix frontend test`
Expected: **44 passed**。计数随任务推移增长：Task 9 引入检查器后为 29，其后的三轮加固把
用例加到 44（`scripts/check-discipline.test.mjs` 现含 22 条）。参考值以下面 Gate 表的实测为准。

**`test` 脚本必须显式限定范围。** 裸 `node --test`（无路径参数）会递归发现 `frontend/` 下所有 `*.test.*`，于是把 `src/` 下的 **Vitest** 测试（用了 `?raw` 这类 Vite 专有导入）也卷进来，在 Node 的 runner 下直接崩溃；`browser-tests/` 下的 **Playwright** 测试同理。这个回归是 Task 3 引入 `src/design/globals.test.ts` 时产生的，Task 6 发现并修复为：

```bash
node --experimental-strip-types --test "*.test.js" "react/**/*.test.mjs" "scripts/**/*.test.mjs"
```

两个坑：Node 把 `--test` 的**目录参数当文件处理**，所以不能写 `node --test react scripts`（会报 `not ok - react`）；glob 必须加引号，避免被 shell 提前展开。

Run: `npm --prefix frontend run typecheck`
Expected: 通过（`tsconfig.react.json` 只 include `react/**`，新增 `src/` 不影响它）

- [ ] **Step 4: 写阶段记录**

创建 `docs/implementation/react-rewrite-plan-1.md`：

```markdown
# React 重写 · 计划 1 阶段记录：骨架、设计系统与行为清单

日期：2026-09-19
设计：[`../superpowers/specs/2026-09-19-react-rewrite-design.md`](../superpowers/specs/2026-09-19-react-rewrite-design.md)
计划：[`../superpowers/plans/2026-09-19-react-rewrite-plan-1-foundation.md`](../superpowers/plans/2026-09-19-react-rewrite-plan-1-foundation.md)
状态：**完成**

## 1. 产出

- 新版应用骨架：`frontend/src/`，独立 Vite 配置 `vite.app.config.mjs`
- 设计系统基础：beautiful-ui 基础层、思源黑体分包、免费图标策略
- 行为清单：`docs/implementation/behavior-inventory.md`，机械提取 N 条
- 对照脚手架：Playwright `legacy` / `next` 双 project，请求序列 diff 工具
- 硬纪律门禁：`npm --prefix frontend run check:discipline`

## 2. 实测数据

| 项 | 值 |
| --- | --- |
| 行为清单条数 | 待填 |
| 思源黑体分片数与体积 | 待填 |
| 新版首屏 bundle | 待填 |

## 3. 门禁结果

| Gate | 命令 | 结果 |
| --- | --- | --- |
| 新版聚合 | `npm --prefix frontend run gate:app` | 待填 |
| 旧版单元 | `npm --prefix frontend test` | 待填 |
| 旧版浏览器 | `npm --prefix frontend run test:browser:app -- --project=legacy` | 待填 |

## 4. 与设计的偏差

逐条记录实施中发现的设计问题或偏离。若某条偏离影响后续计划，必须回头修订设计文档。
```

把「待填」替换为实际数值。

- [ ] **Step 5: 提交**

```bash
git add frontend/package.json docs/implementation/react-rewrite-plan-1.md docs/implementation/behavior-contracts.md
git commit -m "docs: 记录 React 重写计划 1 阶段产出与门禁结果"
```

---

## 完成标准

本计划完成的判据：

1. `npm --prefix frontend run gate:app` 退出码为 0；
2. `npm --prefix frontend test` 为 **44 passed**（限定范围后含 `scripts/check-discipline.test.mjs` 的 22 条）；
3. 删除 `.playwright-data/` 后，`npm --prefix frontend run build` 重建旧版 bundle，`npm --prefix frontend run test:browser:app -- --project=legacy` 为 **74 passed，0 failed**；
4. `docs/implementation/behavior-inventory.md` 的条数与 `index.html` 指令计数一致（该文件只反映 Alpine 来源，不含断言线索）；`docs/implementation/behavior-contracts.md` 已覆盖 `test_story_ui.py` 的断言线索；
5. 新版应用在浏览器中可启动，且中文样本以思源黑体渲染；
6. 心智检查：`frontend/app.js`、`frontend/index.html`、`frontend/react/` 的 git 状态与本计划开始时一致（未被修改）。

## 不在本计划范围

- domain 层搬运（计划 2）
- services 层（计划 3）
- 任何业务界面（计划 4 起）
- 删除 `tests/test_story_ui.py`（计划 9，届时行为清单已完整）
- 旧版文件归档与切换（计划 9）
