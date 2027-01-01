import { expect, test, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * 中栏工作面互斥与版本页最小宽度（2026-12-13 前端评审 P0）。
 *
 * jsdom 不做布局：版本页 340px 固定左列把详情压成 68px 这种问题只有真浏览器
 * 量得出来。这两条同时守住两件事：打开版本管理先收起文稿栏；设置与版本不会
 * 同时占着中栏、也不会同时高亮。
 */

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test.use({ viewport: { width: 1280, height: 900 } });

/** No timeline until the author saves a checkpoint. Cover both the first save and the split layout. */
async function openTimeline(page: Page) {
  const canon = page.getByTestId('version-canon');
  const timeline = canon.getByPlaceholder('搜索修改说明…');
  const firstSave = canon.getByText('还没有保存过设定版本', { exact: true });
  await expect(timeline.or(firstSave)).toBeVisible();
  if (await firstSave.isVisible()) {
    await canon.getByPlaceholder('输入本版说明…').fill('核对人物关系');
    await canon.getByRole('button', { name: '存为新版本' }).click();
  }
  await expect(timeline).toBeVisible();
  return canon;
}

test('手机上不用横向寻找待审提案，四个版本入口都在首屏内', async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '版本管理' }).click();
  const tabs = page.getByRole('tablist', { name: '版本管理视图' });
  await expect(tabs.getByRole('tab')).toHaveCount(4);
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 680 });
    for (const tab of await tabs.getByRole('tab').all()) {
      await expect(tab).toBeInViewport({ ratio: 0.99 });
    }
  }
  await page.getByTestId('version-tab-proposals').click();
  await expect(page.getByTestId('version-tab-proposals')).toHaveAttribute('aria-selected', 'true');
});

test('opening version history gives it the whole centre pane', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '打开文稿' }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();

  await page.getByRole('button', { name: '版本管理' }).click();

  const versionPane = page.getByTestId('version-pane');
  await expect(versionPane).toBeVisible();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeHidden();

  const paneBox = await versionPane.boundingBox();
  expect(paneBox).not.toBeNull();
  // 1280 窗口扣掉 240px 轨道后，整块中栏还剩 ~1000px；以前这里只剩 408px。
  expect(paneBox!.width).toBeGreaterThan(900);

  const canon = await openTimeline(page);
  const canonBox = await canon.boundingBox();
  expect(canonBox!.width).toBeGreaterThan(900);
  expect(await canon.evaluate((node) => getComputedStyle(node).gridTemplateColumns)).toMatch(/^340px/);
});

test('settings and version never share the centre pane', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '版本管理' }).click();
  await expect(page.getByTestId('version-pane')).toBeVisible();

  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-pane')).toBeVisible();
  await expect(page.getByTestId('version-pane')).toBeHidden();

  await expect(page.getByRole('button', { name: '设置', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: '版本管理' })).toHaveAttribute('aria-pressed', 'false');
});

test.describe('narrow container', () => {
  test.use({ viewport: { width: 760, height: 900 } });

  test('stacks the version timeline above the detail instead of squeezing both', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('button', { name: '版本管理' }).click();

    const canon = await openTimeline(page);
    // 容器查询：<768px 时列表固定 240px、详情占剩余高度，不再留一条 68px 的详情缝。
    expect(await canon.evaluate((node) => getComputedStyle(node).gridTemplateRows)).toMatch(/^240px/);
  });
});
