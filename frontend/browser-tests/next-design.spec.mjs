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
