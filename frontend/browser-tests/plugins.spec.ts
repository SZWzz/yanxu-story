import { expect, test } from '@playwright/test';
import { join } from 'node:path';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * The install path end to end: signed package → trust prompt → subprocess → HTTP proxy.
 * The vault (and its plugin trust store) is the throwaway one from playwright.config.ts.
 */

const PACKAGE = join(process.cwd(), '..', 'plugins', 'contrib', 'note_stats-1.0.0.yxplugin');
const DECLARATIVE = join(process.cwd(), '..', 'plugins', 'contrib', 'genre_short_commercial-1.0.0.yxplugin');

test('signed Python plugins require a sandbox before installation and route activation', async ({
  page,
  request,
}) => {
  test.setTimeout(90_000);
  await ensureExistingStoryWorkspace(request);
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: '插件', exact: true }).click();

  await page.getByLabel('选择插件包').setInputFiles(PACKAGE);
  const review = page.getByTestId('plugin-install-review');
  await expect(review).toBeVisible();
  await expect(review).toContainText('Note Statistics');
  await expect(page.getByTestId('plugin-fingerprint')).toContainText('sha256:');

  const capabilities = await request.get('/api/plugins');
  expect(capabilities.ok()).toBeTruthy();
  if ((await capabilities.json()).sandbox_available === false) {
    await expect(review.getByTestId('plugin-python-sandbox-block')).toBeVisible();
    await expect(review.getByRole('button', { name: /^(信任并安装|安装)$/ })).toBeDisabled();
    await expect(page.getByTestId('plugin-row')).toHaveCount(0);
    expect((await request.get('/api/plugins/note_stats/calculate?content=hello')).status()).toBe(404);
    return;
  }
  await page.getByRole('button', { name: /^(信任并安装|安装)$/ }).click();
  const row = page.getByTestId('plugin-row');
  await expect(row).toContainText('note_stats');
  await expect(row).toContainText('已启用');

  // The route is proxied into the sandboxed plugin process, no app restart involved.
  const calculated = await request.get('/api/plugins/note_stats/calculate?content=hello%20world');
  expect(calculated.ok()).toBeTruthy();
  expect(await calculated.json()).toMatchObject({ enabled: true });

  await page.getByRole('button', { name: '卸载 Note Statistics' }).click();
  await page.getByRole('button', { name: '确认卸载' }).click();
  await expect(page.getByTestId('plugin-row')).toHaveCount(0);

  const gone = await request.get('/api/plugins/note_stats/calculate?content=hello');
  expect(gone.status()).toBe(404);
});

test('声明式创作包支持预览、安装、启停和卸载，不依赖 Python 隔离组件', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '插件', exact: true }).click();
  await page.getByLabel('选择插件包').setInputFiles(DECLARATIVE);
  const review = page.getByTestId('plugin-install-review');
  await expect(review).toContainText('无需运行 Python 代码');
  await expect(review.getByTestId('plugin-review-skills')).toBeVisible();
  await review.getByRole('button', { name: /^(信任并安装|安装)$/ }).click();
  const row = page.getByTestId('plugin-row').filter({ hasText: 'genre_short_commercial' });
  await expect(row).toContainText('已启用');
  await row.getByRole('button', { name: /^停用 / }).click();
  await expect(row).toContainText('已停用');
  await row.getByRole('button', { name: /^启用 / }).click();
  await expect(row).toContainText('已启用');
  await row.getByRole('button', { name: /^卸载 / }).click();
  await page.getByRole('button', { name: '确认卸载' }).click();
  await expect(row).toHaveCount(0);
});


test('窄屏显示完整插件名，运行中的待办搜索不受加装题材包影响', async ({ page, request }) => {
  test.setTimeout(90_000);
  await ensureExistingStoryWorkspace(request);
  const state = await (await request.get('/api/plugins')).json();
  test.skip(!state.sandbox_available, '当前系统不能启动隔离插件，拒绝路径由安装测试覆盖');
  const project = encodeURIComponent((await (await request.get('/api/config')).json()).story.projectId);
  const chapter = `清单-${Date.now()}.md`;
  const note = await request.post('/api/notes/' + encodeURIComponent(chapter) + '?project_id=' + project, {
    data: { content: '- [ ] 检查人物称呼', if_absent: true, operation_id: 'plugin-notes-' + Date.now() },
  });
  expect(note.ok()).toBeTruthy();
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: '插件', exact: true }).click();
  const packages = ['search_open_tasks', 'genre_male_system_mystery'];
  const tasks = async () => {
    const result = await request.get('/api/search?q=%40tasks&project_id=' + project);
    expect(result.ok()).toBeTruthy();
    expect((await result.json()).results).toContainEqual(expect.objectContaining({ path: chapter }));
  };
  try {
    for (const id of packages) {
      const file = join(process.cwd(), '..', 'plugins', 'contrib', id + '-1.0.0.yxplugin');
      await page.getByLabel('选择插件包').setInputFiles(file);
      const review = page.getByTestId('plugin-install-review');
      await review.getByRole('button', { name: /^(信任并安装|安装)$/ }).click();
      const row = page.getByTestId('plugin-row').filter({ hasText: id });
      await expect(row).toContainText('已启用', { timeout: 20_000 });
      await tasks();
    }
    await page.setViewportSize({ width: 390, height: 844 });
    const title = '男频系统流与悬疑反转题材包';
    const lines = await page.getByText(title, { exact: true }).evaluate(el => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return range.getClientRects().length;
    });
    expect(lines).toBe(1);
    const item = page.getByTestId('plugin-row').filter({ hasText: title });
    await item.getByLabel(title + ' 权限与来源').click();
    await expect(item.getByText('读取故事资料', { exact: true })).toBeVisible();
    await expect(item.getByText(/^sha256:/)).toBeVisible();
    await page.setViewportSize({ width: 320, height: 760 });
    expect(await item.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await item.getByRole('button', { name: /^停用 / }).click();
    await expect(item).toContainText('已停用');
    await tasks();
  } finally {
    for (const id of packages) await request.delete('/api/plugins/' + id);
  }
});
