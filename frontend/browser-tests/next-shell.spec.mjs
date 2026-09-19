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
