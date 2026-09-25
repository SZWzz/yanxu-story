import { expect, test } from '@playwright/test';

/**
 * F02 的骨架三格（docs/superpowers/plans/2026-09-22-frontend-workspace-polish-plan.md §F02）：
 * 输入区不随界面状态跳、对话共享一条 720–800px 的居中阅读栏、窄屏不出现页面级横溢。
 *
 * 三格都必须量在真浏览器里：jsdom 不排版，`flex-1` 有没有生效、有没有横向溢出，
 * 单元测试看不见（F01 就是靠真浏览器才量到 604px 的跳变与 390px 的 6px 溢出）。
 *
 * 这里的任务**一律用唯一标题从服务端建**，不走「新建创作任务」按钮：整门共用一个临时 vault，
 * 而 `shell.spec.ts` 会把服务端列出的每条 session 标题当正则去匹配侧栏按钮 —— 两条同名
 * 「未命名任务」会让它一次命中两个元素（第一版就是这么把邻居规格弄红的）。
 */

const composer = (page: import('@playwright/test').Page) => page.getByTestId('composer');

/** 输入区底沿到视口底沿的距离：计划要的是 16–24px 安全边距。 */
async function composerBottomGap(page: import('@playwright/test').Page) {
  const box = await composer(page).boundingBox();
  if (!box) throw new Error('输入区没渲染出来');
  return Math.round(page.viewportSize()!.height - (box.y + box.height));
}

async function newTask(request: import('@playwright/test').APIRequestContext, tag: string) {
  const config = await (await request.get('/api/config')).json();
  const project: string = config.story.projectId;
  const title = `阅读栏判据-${tag}-${Date.now()}`;
  const created = await request.post(`/api/agent/sessions?project_id=${encodeURIComponent(project)}`, {
    data: { title },
  });
  expect(created.ok()).toBe(true);
  return title;
}

async function openTask(page: import('@playwright/test').Page, title: string) {
  await page.goto('/');
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  await page.getByRole('button', { name: new RegExp(title) }).click();
  await page.waitForTimeout(700);
}

test.describe('阅读栏与稳定的输入区', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('输入区在空态与工作态都贴底，距离同一档', async ({ page, request }) => {
    await page.goto('/');
    await page.waitForSelector('aside[aria-label="项目与创作任务"]');

    const emptyGap = await composerBottomGap(page);
    expect(emptyGap, `未打开任务时输入区距底 ${emptyGap}px`).toBeGreaterThanOrEqual(16);
    expect(emptyGap, `未打开任务时输入区距底 ${emptyGap}px`).toBeLessThanOrEqual(24);

    await openTask(page, await newTask(request, 'gap'));

    const workingGap = await composerBottomGap(page);
    expect(workingGap, `打开任务后输入区距底 ${workingGap}px`).toBeGreaterThanOrEqual(16);
    expect(workingGap, `打开任务后输入区距底 ${workingGap}px`).toBeLessThanOrEqual(24);
    // 计划要的那一句：所有状态共用可伸缩内容区。两档之差不得超过一个行高。
    expect(Math.abs(emptyGap - workingGap), `空态 ${emptyGap} 与工作态 ${workingGap} 之间的跳变`).toBeLessThanOrEqual(4);
  });

  test('对话内容共享一条不超过 800px 的居中阅读栏', async ({ page, request }) => {
    await openTask(page, await newTask(request, 'width'));
    const transcript = page.getByRole('list', { name: '任务记录' });
    await expect(transcript).toBeVisible();
    const pane = await page.getByRole('region', { name: '当前任务对话' }).boundingBox();
    const box = await transcript.boundingBox();
    const width = box?.width ?? 0;
    expect(width, `宽屏下阅读列实测 ${width}px（对话面 ${pane?.width}px）`).toBeLessThanOrEqual(800);
    expect(width).toBeGreaterThan(360);
    // 居中：左右留白大致相等，而不是把正文推到一边。
    const leftGap = (box?.x ?? 0) - (pane?.x ?? 0);
    const rightGap = (pane?.x ?? 0) + (pane?.width ?? 0) - ((box?.x ?? 0) + width);
    expect(Math.abs(leftGap - rightGap), `左 ${leftGap} 与右 ${rightGap} 不对称`).toBeLessThanOrEqual(2);
  });
});

test.describe('窄屏', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('390px 下没有页面级横向溢出', async ({ page }) => {
    await page.goto('/');
    await page.waitForSelector('aside[aria-label="项目与创作任务"]');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `页面级横溢 ${overflow}px`).toBeLessThanOrEqual(0);

    // 展开侧栏是浮层，不该把正文挤出去。
    await page.getByRole('button', { name: '展开任务侧栏' }).click();
    await page.waitForTimeout(500);
    const afterExpand = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(afterExpand, `展开抽屉后页面级横溢 ${afterExpand}px`).toBeLessThanOrEqual(0);
  });
});
