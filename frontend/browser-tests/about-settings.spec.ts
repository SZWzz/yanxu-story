import { expect, test, type Page } from '@playwright/test';

import { measureContrast } from './contrast';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

const latestApi = 'https://api.github.com/repos/SZWzz/yanxu-story/releases/latest';
const releasesListApi = 'https://api.github.com/repos/SZWzz/yanxu-story/releases?per_page=20';

function isPrereleaseVersion(version: unknown): boolean {
  return /(?:^|[^a-zA-Z])(?:a|b|rc)\d+/i.test(String(version || '')) || String(version || '').includes('-');
}

async function openAbout(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '关于', exact: true }).click();
  await expect(page.getByTestId('about-panel')).toBeVisible();
}

test('插件位于外观与关于之间，版本来自后端，更新只在点击后查询', async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const config = await (await request.get('/api/config')).json();
  const prerelease = isPrereleaseVersion(config.version);
  let checks = 0;
  await page.route(prerelease ? releasesListApi : latestApi, async (route) => {
    checks += 1;
    const item = { tag_name: 'v999.0.0', draft: false, prerelease };
    await route.fulfill({ json: prerelease ? [item] : item });
  });
  await openAbout(page);
  const nav = page.getByRole('navigation', { name: '设置分组' });
  const labels = await nav.getByRole('button').allTextContents();
  expect(labels.slice(-3).map((label) => label.slice(0, 2))).toEqual(['外观', '插件', '关于']);
  const about = page.getByTestId('about-panel');
  await expect(about.getByTestId('about-version')).toHaveText(`v${String(config.version).replace(/^[vV]/, '')}`);
  expect(config.harnessVersion).toBeTruthy();
  await expect(about.getByTestId('about-harness-version')).toHaveText(`v${String(config.harnessVersion).replace(/^[vV]/, '')}`);
  await expect(about.getByRole('link', { name: 'GitHub · SZWzz/yanxu-story' })).toHaveAttribute('href', 'https://github.com/SZWzz/yanxu-story');
  expect(checks).toBe(0);
  await about.getByRole('button', { name: '检查更新' }).click();
  await expect(about.getByRole('status')).toHaveText('发现新版本 v999.0.0');
  expect(checks).toBe(1);
  await expect(about.getByRole('link', { name: '查看发布说明' })).toHaveAttribute('href', 'https://github.com/SZWzz/yanxu-story/releases/tag/v999.0.0');

  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await openAbout(page);
    await expect(about.getByTestId('about-version')).toContainText(String(config.version));
    await expect(about.getByTestId('about-harness-version')).toContainText(String(config.harnessVersion));
    expect((await measureContrast(about.getByText('本地优先的长篇创作工作区'))).ratio).toBeGreaterThanOrEqual(4.5);
    await page.screenshot({ path: testInfo.outputPath(`about-${theme}.png`) });
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(about).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await expect.poll(async () => {
    const versionLeft = await about.getByTestId('about-version').evaluate((node) => node.getBoundingClientRect().left);
    const harnessLeft = await about.getByTestId('about-harness-version').evaluate((node) => node.getBoundingClientRect().left);
    return Math.abs(versionLeft - harnessLeft);
  }).toBeLessThanOrEqual(1);
  await page.getByRole('button', { name: /设置分组/ }).click();
  await expect(page.getByRole('option', { name: /关于$/ })).toBeVisible();
  await page.getByRole('option', { name: /关于$/ }).click();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('listbox')).not.toBeVisible();
  await expect(about).toBeVisible();
  await about.getByTestId('about-version').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('about-narrow.png') });
});

test('没有可查询的版本或网络失败时如实说明，并允许重试', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  let state: 'missing' | 'offline' | 'current' = 'missing';
  const config = await (await page.request.get('/api/config')).json();
  const prerelease = isPrereleaseVersion(config.version);
  const channelLabel = prerelease ? '内测预览版本' : '正式版本';
  await page.route(prerelease ? releasesListApi : latestApi, async (route) => {
    if (state === 'missing') await route.fulfill({ status: 404, json: { message: 'Not Found' } });
    else if (state === 'offline') await route.abort('failed');
    else {
      const item = { tag_name: `v${config.version}`, draft: false, prerelease };
      await route.fulfill({ json: prerelease ? [item] : item });
    }
  });
  await openAbout(page);
  const about = page.getByTestId('about-panel');
  await expect(about.getByTestId('about-version')).toContainText(String(config.version));
  await about.getByRole('button', { name: '检查更新' }).click();
  await expect(about.getByRole('status')).toContainText(`未找到可公开查询的${channelLabel}`);
  state = 'offline';
  await about.getByRole('button', { name: '检查更新' }).click();
  await expect(about.getByRole('status')).toContainText('无法连接 GitHub');
  state = 'current';
  await about.getByRole('button', { name: '检查更新' }).click();
  await expect(about.getByRole('status')).toHaveText(`当前已是最新${channelLabel}。`);
});

// These are existing-workspace settings tests; fresh initialization owns a
// separate empty vault in onboarding.spec.ts.
test.beforeAll(async ({ request }) => {
  const config = await (await request.get('/api/config')).json();
  const id = config.defaultStoryProjectId || 'default';
  const catalog = await (await request.get('/api/story/projects')).json();
  if (catalog.projects.some((project: { id: string }) => project.id === id)) return;
  const implicit = catalog.unclaimed_projects.some((project: { id: string }) => project.id === id);
  const response = await request.post(implicit ? `/api/story/projects/${encodeURIComponent(id)}/claim` : '/api/story/projects', { data: { project_id: id, name: '界面设置回归作品' } });
  expect(response.ok()).toBe(true);
});

test('设置里有插件组：空目录说明怎么安装', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '插件', exact: true }).click();

  const panel = page.getByTestId('plugins-settings');
  await expect(panel).toBeVisible();
  await expect(panel.getByRole('button', { name: '安装插件' })).toBeVisible();
  await expect(panel.getByText('还没有安装插件')).toBeVisible();
  await expect(panel.getByText('.yxplugin').first()).toBeVisible();
});
