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

    await page.getByRole('button', { name: '放大' }).click();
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
    await switcher.getByRole('button', { name: '任务' }).click();
    await expect(conversation).toBeVisible();
    await expect(dock).toBeHidden();
  });

  test('the collapsed rail never wraps its text into a single column', async ({ page }) => {
    await page.goto('/');
    // A footer label, not the empty-list message: T14 made the rail server-backed, so
    // "no tasks" is no longer something a run can count on. The wrapping risk is the
    // same for any CJK string in the 36px rail.
    const emptyState = page.getByText('文稿工作区');
    await expect(emptyState).toBeInViewport();
    const box = await emptyState.boundingBox();
    // The regression is vertical wrapping: 7 characters one per line stacks to
    // ~164px (7 line boxes plus the element's own py-3). A single clipped line
    // measures ~44px, so 60 separates the two without tracking exact metrics.
    expect(box!.height).toBeLessThan(60);
  });
});
