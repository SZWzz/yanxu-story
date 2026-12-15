import { expect, test } from '@playwright/test';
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

  const canon = page.getByTestId('version-canon');
  await expect(canon).toBeVisible();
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

    const canon = page.getByTestId('version-canon');
    await expect(canon).toBeVisible();
    // 容器查询：<768px 时列表固定 240px、详情占剩余高度，不再留一条 68px 的详情缝。
    expect(await canon.evaluate((node) => getComputedStyle(node).gridTemplateRows)).toMatch(/^240px/);
  });
});
