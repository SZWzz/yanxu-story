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

// 思源黑体覆盖的自动化守卫。防的是**本机看不见**的回归：去掉 fonts.css 的覆盖后，
// 浏览器会静默回落到系统字体栈——macOS 上中文照样渲染得很好，没有计算样式与下载行为
// 就完全看不出来。今天被自动化的只有「文件存在 + 字节数 + globals.css 字符串匹配」，
// 没有任何一条断言真正落在 fonts.css 上，这条补上。
test("思源黑体覆盖生效，且 unicode-range 仍约束分片下载", async ({ page }) => {
  const shardRequests = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.endsWith(".woff2")) shardRequests.push(request.url());
  });

  await page.goto("/app.html");
  // 等字体真正加载完再计数，否则请求还在陆续发出，断言会读到半程数字。
  await page.evaluate(() => document.fonts.ready.then(() => undefined));

  const family = await page.evaluate(() => getComputedStyle(document.body).fontFamily);
  expect(
    family,
    `body 的计算字体是「${family}」，说明 fonts.css 对 --font-sans / --default-font-family 的覆盖没有生效`,
  ).toMatch(/^"?Source Han Sans SC"?/);

  // 下限 0 之上：覆盖一旦失效到完全不加载字体，中文会静默回落到系统字体。
  expect(shardRequests.length, "页面没有请求任何 woff2 分片，字体覆盖没有生效").toBeGreaterThan(0);
  // 上限：`unicode-range` 一旦失效（例如区间写法非法、整条 descriptor 被丢弃），每张 face
  // 都会声称覆盖全部码位，浏览器就会把整个载荷拉下来——**这条断言是 unicode-range 的哨兵**，
  // 判据是**载荷规模**，不是历史实测值：
  //   · 本仓载荷 = 3 个字重 × 114 片 = **342** 片（`src/design/fonts.css` 有 342 条 `@font-face`，
  //     `public/fonts/` 下 342 个 `cjk-{400,500,700}-*.woff2`）；
  //   · 全失效 → 342 片，远超上限；
  //   · **单个字重**失效 → 也多拉 114 片（约 190 片），同样被抓住。
  // 因此上限要**明显高于**正常值（否则正常增长会天天假红），又要**低于单字重失效**的增量
  // （否则「只坏掉一个字重」这种更可能的半失效形不成失败）。
  //
  // 实测（本任务收口时在最终代码树上各测一遍）：
  //   · 冷启动（`rm -rf .playwright-data` 后的空库）→ **57 片**，两次一致；
  //   · 库里有项目、首页因此渲染出网格/欢迎态 → **76 片**。
  // 这个数字随页面上的中文文案量变化（首页文案是其中一部分），所以上限按最坏实测值取 128：
  // 最坏实测值的约 1.7 倍余量，仍远低于单字重失效的约 190。
  expect(shardRequests.length, `实际请求了 ${shardRequests.length} 个 woff2 分片`).toBeLessThanOrEqual(
    128,
  );
});
