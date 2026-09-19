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
