import { expect, test, type Page } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

async function openDefaultWorkspace(page: Page) {
  const config = await (await page.request.get('/api/config')).json();
  const catalog = await (await page.request.get('/api/story/projects')).json();
  if (!catalog.projects.some((project: { id: string }) => project.id === config.story.projectId)) {
    expect((await page.request.post('/api/story/projects', { data: { project_id: config.story.projectId, name: '文稿加载测试' } })).ok()).toBe(true);
  }
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
}

async function holdNextFeatureScript(page: Page) {
  const initialScripts = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  let release!: () => void;
  const requestSeen = page.waitForRequest((request) =>
    /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(request.url()) && !initialScripts.has(request.url()),
  { timeout: 10_000 });
  const gate = new Promise<void>((resolve) => { release = resolve; });

  await page.route('**/static/assets/*.js', async (route) => {
    if (initialScripts.has(route.request().url())) {
      await route.continue();
      return;
    }
    await gate;
    await route.continue();
  });

  return { requestSeen, release };
}

test('文稿首次打开等待编辑器 chunk，加载期间返回不会让迟到结果重开工作区', async ({ page }) => {
  await openDefaultWorkspace(page);
  const held = await holdNextFeatureScript(page);
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await held.requestSeen;

  await expect(page.getByTestId('文稿-loading')).toBeVisible();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toHaveCount(0);
  await page.getByRole('button', { name: '返回工作区' }).click();
  await expect(page.getByTestId('文稿-loading')).toHaveCount(0);

  held.release();
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
});

test('编辑器模块等作者选中文稿后再加载，且加载完成后恢复可编辑正文', async ({ page, request }) => {
  const projectId = (await (await request.get('/api/config')).json()).story.projectId as string;
  const name = `lazy-editor-${Date.now()}`;
  const seeded = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${projectId}`, {
    data: { content: '# 延迟编辑器\n', if_absent: true, operation_id: `lazy-editor-${name}` },
  });
  expect(seeded.status()).toBe(200);

  await openDefaultWorkspace(page);
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
  const editorRequest = page.waitForRequest((requestEvent) =>
    /\/static\/assets\/MarkdownEditor-[^/]+\.js(?:\?|$)/u.test(requestEvent.url()),
  { timeout: 10_000 });
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  await editorRequest;
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
});

test('文稿 chunk 未完成时切项目，旧项目的迟到加载不挂到新项目', async ({ page, request }) => {
  const projectId = `lazy-doc-${Date.now()}`;
  const created = await request.post('/api/story/projects', {
    data: { project_id: projectId, name: 'Lazy Document Project', description: 'document lazy-loading isolation test' },
  });
  expect(created.ok()).toBe(true);

  await openDefaultWorkspace(page);
  await page.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('project-switcher')).toBeVisible();
  await page.getByTestId('project-switcher').getByRole('button', { name: '关闭' }).click();
  const held = await holdNextFeatureScript(page);
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await held.requestSeen;
  await expect(page.getByTestId('文稿-loading')).toBeVisible();

  await page.getByRole('button', { name: '切换项目' }).click();
  const switcher = page.getByTestId('project-switcher');
  await expect(switcher).toBeVisible();
  await selectAndSwitchProject(page, 'Lazy Document Project');
  await expect(page.getByTestId('workspace-status')).toContainText(projectId, { timeout: 10_000 });
  await expect(page.getByTestId('文稿-loading')).toHaveCount(0);

  held.release();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toHaveCount(0);
  await expect(page.getByTestId('文稿-load-error')).toHaveCount(0);
});

test('文稿 chunk 失败时提供局部返回，手动刷新后可恢复', async ({ page }) => {
  await openDefaultWorkspace(page);
  const initialScripts = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  let featureRequests = 0;
  let failedFeatureUrl = '';
  let retriedFailedFeature = false;
  await page.route('**/static/assets/*.js', async (route) => {
    if (initialScripts.has(route.request().url())) {
      await route.continue();
      return;
    }
    featureRequests += 1;
    if (featureRequests === 1) {
      failedFeatureUrl = route.request().url();
      await route.abort('connectionreset');
      return;
    }
    if (route.request().url() === failedFeatureUrl) retriedFailedFeature = true;
    await route.continue();
  });

  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByTestId('文稿-load-error')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('alert')).toContainText('需要更新页面');
  await page.getByRole('button', { name: '返回工作区' }).click();
  await expect(page.getByTestId('文稿-load-error')).toHaveCount(0);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible({ timeout: 10_000 });
  expect(featureRequests).toBeGreaterThanOrEqual(2);
  expect(retriedFailedFeature).toBe(true);
});
