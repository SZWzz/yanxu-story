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

/** 输入区底沿到内容区底沿（状态栏顶沿，无状态栏时为视口底沿）的距离。 */
async function composerBottomGap(page: import('@playwright/test').Page) {
  const box = await composer(page).boundingBox();
  if (!box) throw new Error('输入区没渲染出来');
  const statusBar = await page.getByTestId('workspace-status-bar').boundingBox().catch(() => null);
  const floor = statusBar ? statusBar.y : page.viewportSize()!.height;
  return Math.round(floor - (box.y + box.height));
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

/**
 * 取一个会随动画变化的几何量：连续 3 帧一致才算稳定。
 *
 * 2026-11-02 独立复核 R-UI-01：抽屉收起与首页→会话的输入区位移动画都是
 * 480ms 级的过渡，单帧取样会把「动画中间态」当成最终布局（实测正文 126px）。
 * 这里断言的是**最终状态**，所以等它稳定，而不是用固定等待或删断言。
 */
async function settled<T>(
  page: import('@playwright/test').Page,
  read: () => Promise<T>,
  { timeout = 8_000, interval = 120 }: { timeout?: number; interval?: number } = {},
): Promise<T> {
  const deadline = Date.now() + timeout;
  let previous = await read();
  let unchanged = 1;
  while (Date.now() < deadline) {
    await page.waitForTimeout(interval);
    const current = await read();
    unchanged = JSON.stringify(current) === JSON.stringify(previous) ? unchanged + 1 : 1;
    previous = current;
    if (unchanged >= 3) break;
  }
  return previous;
}

async function openTask(page: import('@playwright/test').Page, title: string) {
  await page.goto('/');
  await page.waitForSelector('[data-testid="app-nav-rail"]');
  // 窄视口下侧栏是折叠的，而折叠后那一列已经 inert（F02 第 1 片：隐形控件退出焦点序列），
  // 所以这里必须先把它展开 —— 直接点会撞在"根本点不到"上。
  const expand = page.getByRole('button', { name: '展开任务侧栏' });
  if (await expand.count()) {
    await expand.click();
    await page.waitForTimeout(500);
  }
  await page.getByRole('navigation', { name: '当前项目的创作任务' }).getByRole('button', { name: new RegExp(title) }).click();
  await page.waitForTimeout(700);
  // F06 第 1 片之后，窄屏抽屉在选中任务时**自己收起**（`ProjectShell.selectTask`），
  // 所以这里这次显式收起只是安全网：常驻栏那一档不会自动收，几何还得靠它。
  // 用栏里那个「折叠任务侧栏」而不是遮罩：遮罩铺满整屏，它的中心点落在抽屉自己身上，
  // Playwright 会判成"被别的元素挡住"。
  const collapse = page.getByRole('button', { name: '折叠任务侧栏' });
  if (await collapse.count()) {
    await collapse.click();
    await page.waitForTimeout(500);
  }
}

test('窄屏抽屉：选中一格之后抽屉自己收起，正文不被自己的列表盖住', async ({ page, request }) => {
  // 这一条把 F06 裁下来的交互钉住：作者点任务是为了看这一格的回答。
  const title = await newTask(request, 'drawer');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.waitForSelector('[data-testid="app-nav-rail"]');
  await page.getByRole('button', { name: '展开任务侧栏' }).click();
  await expect(page.getByRole('navigation', { name: '当前项目的创作任务' })).toBeVisible();

  await page.getByRole('navigation', { name: '当前项目的创作任务' }).getByRole('button', { name: new RegExp(title) }).click();

  await expect(page.getByRole('button', { name: '展开任务侧栏' })).toBeVisible({ timeout: 8_000 });
  await expect(page.getByRole('region', { name: '当前任务对话' })).toBeVisible();
  // 列表收起之后不许还盖在正文上：抽屉是 fixed 浮层，展开时才存在。
  // 量的不是"存不存在"而是"盖不盖"：收起之后侧栏退回 36px 的常驻条（`data-rail-mode=inline`），
  // 它的右沿不许越过正文的左沿。`toBeHidden()` 量不到这件事 —— 那一条窄条本来就还在屏幕上。
  // 收起是过渡动画：等几何稳定后再量最终状态（R-UI-01）。
  const geometry = await settled(page, () =>
    page.evaluate(() => {
      const box = (selector: string) => {
        const rect = document.querySelector(selector)?.getBoundingClientRect();
        return rect ? { left: Math.round(rect.left), right: Math.round(rect.right), width: Math.round(rect.width) } : null;
      };
      return {
        drawerCount: document.querySelectorAll('[data-rail-mode]').length,
        rail: box('[data-testid="app-nav-rail"]'),
        conversation: box('[aria-label="当前任务对话"]'),
      };
    }),
  );
  expect(geometry.drawerCount).toBe(0);
  expect(geometry.rail?.right ?? 9999).toBeLessThanOrEqual(geometry.conversation?.left ?? -1);
  expect(geometry.conversation?.width ?? 0).toBeGreaterThan(300);
});

test.describe('阅读栏与稳定的输入区', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('输入区：首页是居中构图，进入会话后贴底', async ({ page, request }) => {
    await page.goto('/');
    await page.waitForSelector('[data-testid="app-nav-rail"]');

    // 首页合同（2026-11-02 复核后记录）：logo/提示/输入区/起步卡/热力图是一个整体居中的
    // hero 构图，输入区**不**贴底；进入会话后才切到贴底的工作态。旧断言要求两种状态都
    // 16–24px，那是 F02 之前“所有状态贴底”的合同，和现行首页设计冲突。
    // 决定记录：docs/implementation/reviews/2026-11-02-hup-review-fixes.md「布局合同决定」。
    const homeGap = await settled(page, () => composerBottomGap(page));
    expect(homeGap, `首页输入区距底 ${homeGap}px（hero 构图，不贴底）`).toBeGreaterThan(100);
    const starters = page.getByRole('region', { name: '创作起步提示' });
    await expect(starters).toBeVisible();
    const starterBox = await starters.boundingBox();
    const composerBox = await composer(page).boundingBox();
    expect(starterBox && composerBox, '起步卡或输入区没渲染出来').toBeTruthy();
    expect(
      starterBox!.y,
      `首页输入区应排在起步卡之上：输入区底沿 ${Math.round(composerBox!.y + composerBox!.height)}，起步卡顶沿 ${Math.round(starterBox!.y)}`,
    ).toBeGreaterThanOrEqual(composerBox!.y + composerBox!.height - 1);

    await openTask(page, await newTask(request, 'gap'));

    // 会话合同：工作态输入区贴底，留出紧贴底部状态栏的安全边距（pb-3 = 12px）。
    const workingGap = await settled(page, () => composerBottomGap(page));
    expect(workingGap, `打开任务后输入区距底 ${workingGap}px`).toBeGreaterThanOrEqual(8);
    expect(workingGap, `打开任务后输入区距底 ${workingGap}px`).toBeLessThanOrEqual(24);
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
    await page.waitForSelector('[data-testid="app-nav-rail"]');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `页面级横溢 ${overflow}px`).toBeLessThanOrEqual(0);

    // 展开侧栏是浮层，不该把正文挤出去。
    await page.getByRole('button', { name: '展开任务侧栏' }).click();
    await page.waitForTimeout(500);
    const afterExpand = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(afterExpand, `展开抽屉后页面级横溢 ${afterExpand}px`).toBeLessThanOrEqual(0);
  });

  test('正文不被输入区压住：记录列表底沿在输入区之上', async ({ page, request }) => {
    await openTask(page, await newTask(request, 'overlap'));
    const transcript = page.getByRole('list', { name: '任务记录' });
    await expect(transcript).toBeVisible();
    const rows = await transcript.boundingBox();
    const box = await composer(page).boundingBox();
    expect(rows && box, '记录列表或输入区没渲染出来').toBeTruthy();
    expect(
      rows!.y + rows!.height <= box!.y + 1,
      `记录列表底沿 ${Math.round(rows!.y + rows!.height)} 压在输入区顶沿 ${Math.round(box!.y)} 之下`,
    ).toBe(true);
  });
});

test.describe('200% 缩放（等效布局）', () => {
  // 计划要的是「200% 缩放」那一格。Chromium 的界面缩放改变的是每 CSS 像素占多少设备像素，
  // 布局视口因此等价于减半 —— 所以这里量的是 640×400 的等效 CSS 视口，
  // 而不是假装 Playwright 能按下 Ctrl+ +。这一条是**等效布局代理**，不是字面缩放，
  // 记录里也按这个口径写。
  test.use({ viewport: { width: 640, height: 400 } });

  test('等效 200% 缩放：不溢出，且展开入口仍然可用', async ({ page }) => {
    await page.goto('/');
    await page.waitForSelector('[data-testid="app-nav-rail"]');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `页面级横溢 ${overflow}px`).toBeLessThanOrEqual(0);

    const toggle = page.getByRole('button', { name: '展开任务侧栏' });
    await expect(toggle).toBeVisible();
    await toggle.click();
    await page.waitForTimeout(500);
    const aside = page.getByRole('complementary', { name: '项目与创作任务' });
    const box = await aside.boundingBox();
    expect(box?.width, '展开后侧栏宽度').toBeGreaterThanOrEqual(200);
    // 展开之后正文仍然完整可见（浮层不把它挤出去）。
    const afterOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(afterOverflow, `展开后页面级横溢 ${afterOverflow}px`).toBeLessThanOrEqual(0);
  });
});

test.describe('单面模式下的草稿存活', () => {
  test('打开文稿再回来，草稿还在', async ({ page, request }) => {
    // ProjectShell 在 single-pane 下是 `{showTask && <AgentWorkspace/>}`：任务面会被**卸载**。
    // 草稿存在 store 里理论上不丢，但这一句必须量不能推（F03 验收原文：切任务、打开文稿
    // 及折叠输入辅助区不丢草稿）。
    await page.setViewportSize({ width: 700, height: 900 });
    await openTask(page, await newTask(request, 'pane'));
    const box = page.getByRole('textbox', { name: '创作要求' });
    await box.fill('这一段要在两面之间活下来');

    await page.getByRole('button', { name: '打开文稿', exact: true }).click();
    await page.waitForTimeout(700);
    await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();

    // 切回任务面：切换条自己有名字，按它的作用域点，别用裸「任务」二字（会连新建任务一起命中）。
    await page
      .getByRole('navigation', { name: '工作面切换' })
      .getByRole('tab', { name: '对话', exact: true })
      .click();
    await page.waitForTimeout(700);
    await expect(box).toHaveValue('这一段要在两面之间活下来');
  });
});
