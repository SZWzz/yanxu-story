import { expect, test } from '@playwright/test';

/**
 * Responsive shell behaviour, measured in a real browser at fixed viewports.
 * jsdom never lays out, so a "both panes rendered in single-pane mode" bug is
 * invisible to the unit suite: it only shows up as the dock pushing the
 * conversation off screen.
 */

test.describe('wide desktop', () => {
  test.use({ viewport: { width: 1600, height: 900 } });

  test('splits into conversation + dock with a draggable separator', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '打开文稿' }).click();

    const dock = page.getByRole('region', { name: '文稿工作区' });
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    await expect(dock).toBeVisible();
    await expect(conversation).toBeVisible();

    const dockBox = await dock.boundingBox();
    const conversationBox = await conversation.boundingBox();
    expect(dockBox).not.toBeNull();
    expect(conversationBox).not.toBeNull();

    // Side by side, not stacked or overlapping.
    expect(conversationBox!.x + conversationBox!.width).toBeLessThanOrEqual(dockBox!.x + 2);
    // The conversation keeps at least its specified minimum.
    expect(conversationBox!.width).toBeGreaterThanOrEqual(360);
    expect(dockBox!.width).toBeGreaterThanOrEqual(520);

    await expect(page.getByRole('navigation', { name: '工作面切换' })).toBeHidden();
  });

  test('maximize gives the dock the whole area right of the rail', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '打开文稿' }).click();
    const dock = page.getByRole('region', { name: '文稿工作区' });
    const before = (await dock.boundingBox())!.width;

    await page.getByRole('button', { name: '放大', exact: true }).click();
    await expect(dock).toBeVisible();
    const after = (await dock.boundingBox())!.width;
    expect(after).toBeGreaterThan(before);
    await expect(page.getByRole('region', { name: '当前任务对话' })).toBeHidden();

    await page.getByRole('button', { name: '返回任务' }).click();
    await expect(page.getByRole('region', { name: '当前任务对话' })).toBeVisible();
    expect((await dock.boundingBox())!.width).toBeCloseTo(before, -1);
  });
});

test.describe('narrow window', () => {
  test.use({ viewport: { width: 700, height: 900 } });

  test('shows exactly one face and offers a switcher', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '打开文稿' }).click();

    const dock = page.getByRole('region', { name: '文稿工作区' });
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    await expect(dock).toBeVisible();
    // The regression this guards: both panes used to render and overlap.
    await expect(conversation).toBeHidden();

    const switcher = page.getByRole('navigation', { name: '工作面切换' });
    await expect(switcher).toBeVisible();
    await switcher.getByRole('tab', { name: '对话' }).click();
    await expect(conversation).toBeVisible();
    await expect(dock).toBeHidden();
  });

  test('the collapsed rail never wraps its text into a single column', async ({ page }) => {
    await page.goto('/');
    // 首屏 101（Figma 201）之后折叠轨道是**另一套摆法**：只有图标，没有文字。
    // 所以这条量具换成两条真事实：轨道里没有任何可见文案（没有可竖排的字），
    // 而且每一格的点击区域都在 36px 轨道里、高度不超过一行。
    const rail = page.locator('[data-testid="app-nav-rail"][data-rail-compact="true"]');
    await expect(rail).toBeVisible();
    const lines = (await rail.innerText())
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    // 唯一允许出现的是项目标记那一个字（以及未读/待审批徽章数字）；任何更长的文案
    // 都会在 48px 轨道里竖排，那正是这条量具要拦的。
    const nonNumeric = lines.filter((line) => !/^\d+\+?$/.test(line));
    expect(
      nonNumeric.every((line) => [...line].length <= 1) && nonNumeric.length <= 1,
      `折叠轨道里出现了文案：${lines.join(' / ')}`,
    ).toBe(true);

    const buttons = rail.getByRole('button');
    const heights: number[] = [];
    for (let index = 0; index < (await buttons.count()); index += 1) {
      const box = await buttons.nth(index).boundingBox();
      expect(box, '折叠轨道里有一格没有几何尺寸').not.toBeNull();
      heights.push(box!.height);
      expect(box!.width, '折叠轨道里的点击区域宽于轨道').toBeLessThanOrEqual(48);
    }
    expect(heights.length, '折叠轨道里没有可数的控件').toBeGreaterThan(3);
    expect(Math.max(...heights), '折叠轨道里有控件高得多行').toBeLessThan(60);
  });
});
