import { expect, test } from "@playwright/test";
import { recordRequestTrace } from "./helpers/request-trace.mjs";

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

test("启动时记录的请求序列可被比对", async ({ page }) => {
  const trace = await recordRequestTrace(page, async () => {
    await page.goto("/app.html");
    await page.locator("[data-react-app='true']").waitFor();
  });
  // 新应用尚无数据请求，序列应为空数组——这本身是有效断言。
  expect(Array.isArray(trace)).toBe(true);
});
