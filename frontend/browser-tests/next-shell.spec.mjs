import { expect, test } from "@playwright/test";
import { existsSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

// 新版应用的启动冒烟测试。只纳入 next project（`testIgnore` 里的 `**/next-*.spec.mjs`
// 会让它根本不进入 legacy project 的收集结果）——区分新旧两版的是 project 路由本身，
// 而不是「让同一份 spec 在 legacy 下失败」。此处注释与配置保持一致。
test.describe("新版应用骨架", () => {
  // 前置条件：新版 dev server 依赖仓库外字体载荷，载荷缺失时 playwright.config.mjs
  // 会跳过该 webServer。此时若直接跑下面两条用例，只会看到连接被拒的模糊报错；
  // 这条断言把它换成点名 fonts:setup 的失败。
  test("思源黑体载荷存在（新版 dev server 的前置条件）", () => {
    const fontsDir = fileURLToPath(new URL("../public/fonts", import.meta.url));
    const shards = existsSync(fontsDir)
      ? readdirSync(fontsDir).filter((name) => name.endsWith(".woff2"))
      : [];
    expect(
      shards.length,
      "缺少思源黑体分包产物，新版 dev server 无法启动。请先运行：\n" +
        "  npm --prefix frontend run fonts:setup\n" +
        `（期望目录：${resolve(fontsDir)}）`,
    ).toBeGreaterThan(0);
  });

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

// 宽度机制必须被浏览器断言钉住——jsdom 不实现媒体查询，单元测试**永远**验不了它，
// 而失效方式是静默的（内联 style 压过类）。这两条一起构成「宽度机制的哨兵」：
// 只测移动端会漏掉「桌面端宽度根本没生效」，只测桌面端会漏掉内联 style 那个静默失效。
test("移动端抽屉宽度受 300px 上限约束，不受持久化的桌面宽度影响", async ({ page }) => {
  // 用户可能把桌面侧栏拖到 600px；该值不该被套到手机视口上（那会溢出且不可滚动）。
  await page.addInitScript(() => localStorage.setItem("sidebarWidth", "600"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  // 旧版在 ≤768px 隐藏整个 icon rail，移动端只留底部标签栏（否则会出现两个 Files 入口）。
  await expect(page.locator(".icon-rail")).toBeHidden();
  // 打开抽屉再量——量的是用户真正会看到的那个状态（关闭态是 -translate-x-full 的离屏变体）。
  await page.getByRole("button", { name: /文件|Files/ }).last().click();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  const box = await sidebar.boundingBox();
  // `boundingBox()` 在元素不存在或 display:none 时返回 null；少了这条，`?? 0` 会让整条断言恒真。
  expect(box).not.toBeNull();
  expect(box.width).toBeLessThanOrEqual(300);
});

test("桌面端侧栏宽度等于持久化值（宽度确实在 md: 断点被消费）", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("sidebarWidth", "412"));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  await expect(page.locator(".icon-rail")).toBeVisible();
  const box = await page.locator("[data-testid='workspace-sidebar']").boundingBox();
  expect(box).not.toBeNull();
  expect(Math.round(box.width)).toBe(412);
});

test("桌面端折叠后侧栏真正收干净（不留空白柱，且把手已消失）", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  // 未持久化时默认 256px
  await expect.poll(async () => Math.round((await sidebar.boundingBox())?.width ?? -1)).toBe(256);
  await page.locator('[data-nav-icon="panel-toggle"]').click();
  await expect
    .poll(async () => Math.round((await sidebar.boundingBox())?.width ?? -1), {
      message: "折叠后侧栏仍占着宽度——空内容盒被 min-width 撑成了拖不回来的空白柱",
    })
    .toBe(0);
  await expect(page.locator("[data-testid='sidebar-resizer']")).toBeHidden();
});

test("在桌面折叠过的设备跨到移动端，抽屉不能是空的", async ({ page }) => {
  // 折叠态是断点无关的 store 状态（从 localStorage 恢复），而移动端打开路径刻意不清它。
  // 若折叠态把面板内容卸载掉，这里就会打开一个空抽屉——而该视口没有任何控件能恢复。
  await page.addInitScript(() => localStorage.setItem("sidebarPanelCollapsed", "true"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();
  await page.locator(".mobile-bottom-tab").first().click();
  const sidebar = page.locator("[data-testid='workspace-sidebar']");
  const box = await sidebar.boundingBox();
  expect(box).not.toBeNull();
  expect(box.width).toBeGreaterThan(0);
  // 抽屉里必须有真内容，而不是一个空的装饰壳
  await expect(page.locator("#sidebar-file-panel")).toBeVisible();
});

/**
 * 首页统计条的「新建」与侧栏头部开的是**同一个**下拉——而定位锚点由**打开方**提供。
 * 锚点曾经只存在 `FilePanel` 的本地 state 里（登记的 Bundle B 缺口）：从首页打开时拿不到
 * 锚点，下拉落在覆盖层的 `{0, 0}`（左上角），而单测看不见——jsdom 不做布局，
 * `getBoundingClientRect()` 恒为全 0，因此这条只能在浏览器里验：
 *
 *   - 下拉的 `left` 必须**非 0**，且与统计条那个按钮的水平位置对得上；
 *   - 下拉必须落在按钮**下方**（旧版 `rect.bottom + 4`，`app.js:11012`）。
 */
test("首页统计条打开新建下拉：贴着统计条按钮定位，而不是落在左上角", async ({ page, request }) => {
  const projectId = `next-stats-anchor-${Date.now()}`;
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: "统计条锚点" },
  })).ok()).toBeTruthy();
  // 统计条只在当前目录有内容时渲染（`HomeGrid` 的分支），因此得有一篇根层笔记。
  expect((await request.post(
    `/api/notes/${encodeURIComponent("锚点探针.md")}?project_id=${encodeURIComponent(projectId)}`,
    { data: { content: "# 锚点探针\n\n正文。" } },
  )).ok()).toBeTruthy();

  await page.addInitScript((id) => localStorage.setItem("storyProjectId", id), projectId);
  await page.goto("/app.html");
  await expect(page.locator("[data-react-app='true']")).toBeVisible();

  // 统计条的那个「+ 新建」在主内容区里（侧栏头部那个同名按钮在 `#sidebar-file-panel` 里）。
  const statsButton = page.locator("#main-content-area").getByRole("button", { name: "+ 新建", exact: true });
  await expect(statsButton).toBeVisible();
  const anchor = await statsButton.boundingBox();
  await statsButton.click();

  const menu = page.locator("[data-overlay='dropdown']");
  await expect(menu).toBeVisible();
  const placed = await menu.boundingBox();
  // 竖直：贴着按钮**下方 4px**（`app.js:11012` 的 `rect.bottom + 4`）。
  // 没有锚点时下拉落在覆盖层的 `{0, 0}`，这条立刻红（实测差值 300+px）——
  // 这正是 Bundle B 的可证伪形式。
  expect(
    Math.abs(placed.y - (anchor.y + anchor.height + 4)),
    `下拉的 y=${placed.y}，锚点按钮的底部是 ${anchor.y + anchor.height}：从首页打开时没有锚点（Bundle B）`,
  ).toBeLessThanOrEqual(1);
  // 水平：**与锚点水平重叠**即可，不写死是左对齐还是右翻边——那取决于视口宽度与
  // `newDropdownPosition` 的估算宽度（统计条按钮在右端，1280 视口下会走右翻边分支）。
  // 这里钉住的是「横坐标来自锚点」而不是「来自 0」。
  expect(placed.x, `下拉落在 x=${placed.x}（0 = 没有锚点）`).toBeGreaterThan(0);
  expect(placed.x).toBeLessThanOrEqual(anchor.x + anchor.width);
  expect(placed.x + placed.width).toBeGreaterThanOrEqual(anchor.x);
});
