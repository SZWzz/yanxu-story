// 文档会话的浏览器用例（只在 next project 下跑）。
//
// 这一份补的是**单测看不见的那一层**：`DocumentSurface` 的组件测试都显式传 props，
// 因此「`WorkspaceMain` 传错 `projectId`」这类回归在单测里永远不会红——只有真的跑起来
// 才会暴露。三条用例各自钉住一条已经发生过（或在评审里被点名）的缺陷：
//
//   1. 项目切换不得为**旧路径**发出带**新 project_id** 的 `GET /api/notes/<path>`；
//   2. 读取失败后**再点一次**必须真的重发请求（旧实现整个会话内不再重试）；
//   3. 编辑面卸载重挂后，同一份内容只发**一次** `POST`（组件级定时器会留下两个）。
//
// 两个项目里刻意放**同名路径**的笔记：这正是暴露第 1 条的形状——路径一样时，
// 只有 project_id 能说明那条请求是错的。
import { expect, test } from "@playwright/test";
import { recordRequestTrace, waitForNetworkQuiet } from "./helpers/request-trace.mjs";

/** 两个项目都有这一篇（同名路径是第 1 条用例的关键）。 */
const NOTE_PATH = "开篇.md";
const NOTE_CONTENT = "项目甲的正文";

const projectA = `next-doc-a-${Date.now()}`;
const projectB = `next-doc-b-${Date.now()}`;

const QUIET = { idleMs: 1_200 };

async function seed(request, projectId, content) {
  expect((await request.post("/api/story/projects", {
    data: { project_id: projectId, name: `browser ${projectId}` },
  })).ok()).toBeTruthy();
  expect((await request.post(
    `/api/notes/${encodeURIComponent(NOTE_PATH)}?project_id=${encodeURIComponent(projectId)}`,
    { data: { content } },
  )).ok()).toBeTruthy();
}

/** 点树里的那一行。点**名字那一格**：行的几何中心会落在 hover 出来的行内按钮上。 */
async function clickNote(page) {
  await page.locator(`.note-item[data-path="${NOTE_PATH}"] > span[title="开篇"]`).click();
}

test.describe("文档会话（浏览器）", () => {
  test.beforeAll(async ({ request }) => {
    await seed(request, projectA, NOTE_CONTENT);
    await seed(request, projectB, "项目乙的正文");
  });

  test.beforeEach(async ({ page, context }) => {
    await context.addInitScript((projectId) => {
      localStorage.setItem("storyProjectId", projectId);
    }, projectA);
    await page.goto("/app.html");
    await expect(page.locator("[data-react-app='true']")).toBeVisible();
    await waitForNetworkQuiet(page, QUIET);
  });

  test("打开笔记 → 切换项目：不得出现「旧路径 + 新 project_id」的笔记请求", async ({ page }) => {
    // 先在 A 项目里打开这一篇：这一次请求是应该发生的。
    const openTrace = await recordRequestTrace(page, async () => {
      await clickNote(page);
      await waitForNetworkQuiet(page, QUIET);
    });
    expect(openTrace.some((entry) => entry.method === "GET" && entry.path.startsWith(`/api/notes/${encodeURIComponent(NOTE_PATH)}`)))
      .toBe(true);
    await expect(page.locator("[data-note-path] textarea")).toHaveValue(NOTE_CONTENT);

    // 切到 B 项目：旧实现会在子组件的 effect 里拿**旧路径**去新项目读同一篇
    // （`DocumentSurface` 那时接的是 `activeId`，而 effect 先于父组件的 close() 跑）。
    const switchTrace = await recordRequestTrace(page, async () => {
      await page.locator("#project-panel select").selectOption(projectB);
      await waitForNetworkQuiet(page, QUIET);
    });
    // 断言一：切换**没有**为那一篇发出任何笔记请求（带哪个 project_id 都不行）。
    expect(
      switchTrace.filter((entry) => entry.path.startsWith(`/api/notes/${encodeURIComponent(NOTE_PATH)}`)),
      `切换项目时出现了笔记请求：${JSON.stringify(switchTrace)}`,
    ).toEqual([]);
    // 断言二（防空跑）：这次切换确实录到了请求——否则上面那条会因为「什么都没发生」而永远绿。
    expect(switchTrace.length).toBeGreaterThan(0);
    // 切换的语义与旧版一致：当前文档被关闭、URL 回到首页、编辑面消失。
    expect(new URL(page.url()).pathname).toBe("/");
    await expect(page.locator("[data-note-path]")).toHaveCount(0);
  });

  test("读取失败：错误可见，且**再点一次**会真的重发请求（失败可重试）", async ({ page }) => {
    let failures = 0;
    await page.route(`**/api/notes/${encodeURIComponent(NOTE_PATH)}*`, async (route) => {
      if (route.request().method() === "GET" && failures === 0) {
        failures += 1;
        await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "读取失败" }) });
        return;
      }
      await route.continue();
    });

    const firstTrace = await recordRequestTrace(page, async () => {
      await clickNote(page);
      await waitForNetworkQuiet(page, QUIET);
    });
    expect(firstTrace.filter((entry) => entry.method === "GET" && entry.path.includes("/api/notes/")).length).toBe(1);
    // 失败必须有可读文本（不允许无说明的失败态）。
    await expect(page.locator("[role='alert']")).toBeVisible();
    await expect(page.locator("[data-document-status]")).toHaveAttribute("data-document-status", "error");

    // 用户再点一次：旧实现（失败过就不再读）在这里**一个请求都不会发**，
    // 这篇文档只能靠刷新页面恢复。
    const secondTrace = await recordRequestTrace(page, async () => {
      await clickNote(page);
      await waitForNetworkQuiet(page, QUIET);
    });
    expect(
      secondTrace.filter((entry) => entry.method === "GET" && entry.path.includes("/api/notes/")),
      `第二次打开没有重发请求：${JSON.stringify(secondTrace)}`,
    ).toHaveLength(1);
    // 这次成功：错误消失、正文出现。
    await expect(page.locator("[data-document-status]")).toHaveAttribute("data-document-status", "ready");
    await expect(page.locator("[data-note-path] textarea")).toHaveValue(NOTE_CONTENT);
    await page.unroute(`**/api/notes/${encodeURIComponent(NOTE_PATH)}*`);
  });

  test("编辑面卸载重挂：同一份内容只发一次 POST（组件级定时器会发两次）", async ({ page }) => {
    // ── 时序确定化 ────────────────────────────────────────────────────────────
    // 这条用例的两个方向都必须稳定：
    // - **红**（组件级定时器）：旧实例的定时器 + 新实例的定时器各发一次 ⇒ 2 条 POST；
    // - **绿**（store 单定时器）：第二次输入重新武装**同一个**定时器 ⇒ 1 条 POST。
    // 但绿有个前提：两次输入之间那四个 UI 动作（点新建、点 menuitem、等表单、点取消）必须
    // 短于防抖延时，否则第一个定时器会先触发，**正确的实现**也会发出两条 POST——
    // 那时的失败信息与「回退实现」的红一模一样，红绿不稳且不可诊断。
    // 因此这里把延时调大：`/api/config` 的 `autosaveDelayMs` 本来就来自服务端配置
    // （旧版同源，`app.js:1367-1369`），改它等于改**被测行为自身的输入**，不引入第二套时间源。
    // 备选方案都不如它局部：Playwright 的 clock API 会替换整页时钟（风险面大），
    // webServer 的延迟覆盖要动 playwright.config.mjs 且影响所有 next 用例。
    await page.route("**/api/config", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ autosaveDelayMs: 5_000 }),
      }),
    );
    await page.goto("/app.html");
    await expect(page.locator("[data-react-app='true']")).toBeVisible();
    await waitForNetworkQuiet(page, QUIET);
    await clickNote(page);
    await expect(page.locator("[data-note-path] textarea")).toHaveValue(NOTE_CONTENT);
    const textarea = page.locator("[data-note-path] textarea");
    await textarea.click();
    await page.keyboard.type("（改）");

    // 打开项目创建器：`WorkspaceMain` 的就绪分支被表单顶掉，编辑面**卸载**
    // （旧版是 x-show 不卸载；本切片是条件渲染）。随后取消 → 编辑面重挂。
    const trace = await recordRequestTrace(page, async () => {
      await page.locator("#global-new-button").click();
      await page.getByRole("menuitem", { name: "新建项目" }).click();
      await expect(page.locator("#story-project-setup-id")).toBeVisible();
      await page.getByRole("button", { name: "取消" }).click();
      // 重挂之后**再敲一个键**：修前的组件只在 @input 武装定时器，若不输入，两种实现都只有
      // 一个已武装的定时器、都只发一次（这条用例就没有判别力）。输入一次之后，
      // 组件级 ref 的实现会让「旧实例的定时器 + 新实例的定时器」各发一次。
      await expect(page.locator("[data-note-path] textarea")).toBeVisible();
      await page.locator("[data-note-path] textarea").click();
      await page.keyboard.type("二");
      // 等过那个 5 秒的防抖窗口（+ 一点余量）：定时器在 store 里**只有一个**，所以只该有一条。
      await page.waitForTimeout(5_600);
      await waitForNetworkQuiet(page, QUIET);
    });
    const posts = trace.filter(
      (entry) => entry.method === "POST" && entry.path.startsWith(`/api/notes/${encodeURIComponent(NOTE_PATH)}`),
    );
    // 组件级定时器（旧实现）会在新旧两个实例上各留一个，同一份内容打两次 POST；
    // 旧版只有一次。
    expect(posts, `POST 次数不是 1：${JSON.stringify(trace)}`).toHaveLength(1);
    expect(posts[0].path).toContain(`project_id=${projectA}`);
  });
});
