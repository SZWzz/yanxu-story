import { randomUUID } from 'node:crypto';
import { expect, test, type APIRequestContext } from '@playwright/test';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

async function seedReading(request: APIRequestContext) {
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const id = randomUUID();
  const path = encodeURIComponent('风从渡口来-' + id + '.md');
  const query = path + '?project_id=' + encodeURIComponent(project);
  const body = [
    '---', 'tags: [未公开的笔记标签]', '---', '# 风从渡口来', '',
    '第一班渡船还没有到。', '渡口' + 'Harbour'.repeat(25), '',
    '```text', '第一行 $5', '第二行 </script>', '```',
  ].join('\n');
  const note = await request.post('/api/notes/' + query, {
    data: { content: body, if_absent: true, operation_id: 'pw-read-' + id },
  });
  expect(note.ok()).toBe(true);
  return { share: '/api/share/' + query, preview: '/api/export/' + query + '&download=false' };
}

test('分享页只读，重新获取链接保持作品范围，撤销后失效', async ({ request, page }) => {
  const { share } = await seedReading(request);
  const created = await (await request.post(share, { data: { theme: 'dark' } })).json();
  try {
    const status = await (await request.get(share)).json();
    expect(status.url).toBe(created.url);
    const url = new URL(status.url);
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto(url.pathname + url.search);
    await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
    await expect(page.getByRole('main')).toContainText('第一班渡船还没有到。');
    await expect(page.locator('body')).not.toContainText('未公开的笔记标签');
    await expect(page.getByRole('button', { name: '打印' })).toHaveCount(0);
    await expect(page.getByRole('link', { name: '下载 HTML' })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
    await page.getByRole('button', { name: '复制代码' }).click();
    await expect(page.getByText('已复制', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('第二行 </script>');
  } finally {
    expect((await request.delete(share)).ok()).toBe(true);
  }
  const original = new URL(created.url);
  expect((await request.get(original.pathname + original.search)).status()).toBe(404);
});

test('作者打印预览支持下载同一篇文稿，窄屏和纸面都不遮挡正文', async ({ request, page }) => {
  const { preview } = await seedReading(request);
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto(preview);
  const toolbar = page.getByRole('navigation', { name: '打印与导出' });
  const heading = page.getByRole('heading', { name: '风从渡口来' });
  await expect(heading).toBeVisible();
  await expect(toolbar.getByRole('button', { name: '打印' })).toBeVisible();
  await expect(toolbar.getByRole('button', { name: '关闭' })).toBeVisible();
  const bar = (await toolbar.boundingBox())!;
  expect(bar.y + bar.height).toBeLessThanOrEqual((await heading.boundingBox())!.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  const file = page.waitForEvent('download');
  await toolbar.getByRole('link', { name: '下载 HTML' }).click();
  expect((await file).suggestedFilename()).toMatch(/^风从渡口来-.+\.html$/);
  await page.emulateMedia({ media: 'print' });
  await expect(toolbar).toBeHidden();
  await expect(page.locator('.copy-btn')).toBeHidden();
  await expect(page.getByRole('main')).toContainText('第一班渡船还没有到。');
});

test('格式化脚本加载失败仍能阅读已转义的全文', async ({ request, page }) => {
  const { preview } = await seedReading(request);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route('**/marked.min.js', (route) => route.abort());
  await page.goto(preview);
  await expect(page.getByRole('main')).toContainText('第一班渡船还没有到。');
  await expect(page.getByRole('main')).toContainText('第二行 </script>');
  expect(errors).toEqual([]);
});

test('文稿菜单打开当前作品的分享链接，关闭后焦点返回并可再次撤销', async ({ request, page }) => {
  const { share } = await seedReading(request);
  const name = decodeURIComponent(share.slice('/api/share/'.length).split('?')[0]).replace(/\.md$/, '');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  const dock = page.getByRole('region', { name: '文稿工作区' });
  await dock.getByRole('button', { name: '展开草稿树' }).click();
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  const menu = dock.getByRole('button', { name: '文稿更多选项' });
  const panel = page.getByRole('dialog', { name: '分享文稿' });
  const showShare = async () => {
    await menu.click();
    await expect(dock.getByRole('button', { name: '打印与导出' })).toBeVisible();
    await dock.getByRole('button', { name: '分享此文稿…' }).click();
    await expect(panel.getByRole('button', { name: '关闭' })).toBeFocused();
  };
  await showShare();
  await panel.getByRole('button', { name: '生成分享链接' }).click();
  const link = panel.getByLabel('分享链接地址');
  const url = await link.inputValue();
  await page.keyboard.press('Escape');
  await expect(menu).toBeFocused();
  await showShare();
  await expect(link).toHaveValue(url);
  expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByRole('button', { name: '撤销分享' }).click();
  await expect(panel.getByText(/已撤销分享链接/)).toBeVisible();
  const local = new URL(url);
  expect((await request.get(local.pathname + local.search)).status()).toBe(404);
});
