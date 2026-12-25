import { expect, test, type Page } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

async function openDefaultWorkspace(page: Page) {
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

async function openTaskContext(page: Page) {
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '多目标任务' }).click();
}

test('项目管理的脚本与样式只在打开切换器时加载', async ({ page }, testInfo) => {
  await openDefaultWorkspace(page);
  const projectAssets = () => page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/ProjectSwitcher-[^/]+\.(?:js|css)(?:\?|$)/u.test(url)));

  expect(await projectAssets()).toEqual([]);
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await expect(page.getByTestId('project-switcher')).toBeVisible();
  await expect.poll(projectAssets).toHaveLength(2);
  expect((await projectAssets()).some((url) => url.endsWith('.js'))).toBe(true);
  expect((await projectAssets()).some((url) => url.endsWith('.css'))).toBe(true);
  await expect(page.locator('.modal__container')).toHaveCSS('opacity', '1');
  await page.screenshot({ path: testInfo.outputPath('project-switcher.png') });
  await page.getByTestId('project-switcher').getByRole('button', { name: '关闭' }).click();
});

test('工作面分别显示局部加载状态，快速切面后迟到的旧模块不会覆盖当前工作区', async ({ page }) => {
  await openDefaultWorkspace(page);
  const workspaceNav = page.getByRole('navigation', { name: '项目内容' });
  const held = await holdNextFeatureScript(page);

  await workspaceNav.getByRole('button', { name: '故事资料' }).click();
  await held.requestSeen;
  await expect(page.getByTestId('故事资料-loading')).toBeVisible();
  await expect(page.getByTestId('story-panel')).toHaveCount(0);

  await workspaceNav.getByRole('button', { name: '蓝图', exact: true }).click();
  await expect(page.getByTestId('蓝图-loading')).toBeVisible();
  await expect(page.getByTestId('blueprint-workspace')).toHaveCount(0);

  held.release();
  await expect(page.getByTestId('blueprint-workspace')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('story-panel')).toHaveCount(0);
  await expect(page.getByTestId('故事资料-load-error')).toHaveCount(0);

  await workspaceNav.getByRole('button', { name: '交付', exact: true }).click();
  await expect(page.getByTestId('delivery-panel')).toBeVisible({ timeout: 10_000 });
});

test('工作面 chunk 未完成时切项目，旧项目的迟到模块不会挂到新项目', async ({ page, request }) => {
  const projectId = `lazy-area-${Date.now()}`;
  const created = await request.post('/api/story/projects', {
    data: { project_id: projectId, name: 'Lazy Area Project', description: 'workspace lazy-loading isolation test' },
  });
  expect(created.ok()).toBe(true);

  await openDefaultWorkspace(page);
  await page.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('project-switcher')).toBeVisible();
  await page.getByTestId('project-switcher').getByRole('button', { name: '关闭' }).click();
  const held = await holdNextFeatureScript(page);
  let captureStoryRequests = false;
  const storyRequestProjectIds: string[] = [];
  page.on('request', (requestEvent) => {
    if (!captureStoryRequests) return;
    const url = new URL(requestEvent.url());
    if (url.pathname.startsWith('/api/story/')) {
      storyRequestProjectIds.push(url.searchParams.get('project_id') ?? '');
    }
  });
  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '故事资料' }).click();
  await held.requestSeen;
  await expect(page.getByTestId('故事资料-loading')).toBeVisible();

  await page.getByRole('button', { name: '切换项目' }).click();
  await selectAndSwitchProject(page, 'Lazy Area Project');
  await expect(page.getByTestId('workspace-status')).toContainText(projectId, { timeout: 10_000 });
  await expect(page.getByTestId('故事资料-loading')).toBeVisible();

  captureStoryRequests = true;
  held.release();
  await expect(page.getByTestId('story-panel')).toBeVisible({ timeout: 10_000 });
  await expect.poll(() => storyRequestProjectIds.length).toBeGreaterThan(0);
  expect(storyRequestProjectIds).not.toContain('default');
  expect(storyRequestProjectIds).toContain(projectId);
  await expect(page.getByTestId('故事资料-load-error')).toHaveCount(0);
});

test('图谱打开资料的深链在资料面异步挂载后仍选中指定条目', async ({ page, request }) => {
  const projectId = (await (await request.get('/api/config')).json()).story.projectId as string;
  const entityName = `图谱深链-${Date.now()}`;
  const created = await request.post(`/api/story/entities?project_id=${encodeURIComponent(projectId)}`, {
    data: { kind: 'character', name: entityName, summary: '验证图谱到故事资料的深链' },
  });
  expect(created.status()).toBe(200);

  await openDefaultWorkspace(page);
  const workspaceNav = page.getByRole('navigation', { name: '项目内容' });
  await workspaceNav.getByRole('button', { name: '图谱', exact: true }).click();
  const graph = page.getByRole('region', { name: '图谱工作面' });
  await expect(graph.getByRole('button', { name: entityName, exact: true })).toBeVisible({ timeout: 10_000 });
  // 共享 vault 里节点多，切到清单选择节点避免画布节点位置变化导致命中偏差。
  await graph.getByRole('radio', { name: '清单', exact: true }).click();
  await graph.getByRole('button', { name: entityName, exact: true }).click();
  await graph.getByRole('button', { name: '打开资料', exact: true }).click();

  const storyPanel = page.getByTestId('story-panel');
  await expect(storyPanel).toBeVisible({ timeout: 10_000 });
  await expect(storyPanel.getByTestId('story-entity-detail')).toBeVisible({ timeout: 10_000 });
  await expect(storyPanel.getByRole('heading', { name: entityName, exact: true })).toBeVisible();
});

test('创作起步的资料盘点入口进入版本管理提案与盘点工作流', async ({ page }) => {
  await openDefaultWorkspace(page);
  await page.getByRole('button', { name: '启动工作流：资料全量盘点', exact: true }).click();
  const versionPane = page.getByTestId('version-workspace');
  await expect(versionPane).toBeVisible({ timeout: 10_000 });
  await expect(versionPane.getByRole('region', { name: '资料维护工作流' })).toBeVisible({ timeout: 10_000 });
});

const featureFailures = [
  {
    name: '故事资料',
    errorTestId: '故事资料-load-error',
    open: async (page: Page) => {
      await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '故事资料' }).click();
    },
    ready: async (page: Page) => expect(page.getByTestId('story-panel')).toBeVisible({ timeout: 10_000 }),
  },
  {
    name: '蓝图',
    errorTestId: '蓝图-load-error',
    open: async (page: Page) => {
      await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '蓝图', exact: true }).click();
    },
    ready: async (page: Page) => expect(page.getByTestId('blueprint-workspace')).toBeVisible({ timeout: 10_000 }),
  },
  {
    name: '交付',
    errorTestId: '交付-load-error',
    open: async (page: Page) => {
      await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '交付', exact: true }).click();
    },
    ready: async (page: Page) => expect(page.getByTestId('delivery-panel')).toBeVisible({ timeout: 10_000 }),
  },
  {
    name: '多目标任务',
    errorTestId: '多目标任务-load-error',
    open: openTaskContext,
    ready: async (page: Page) => expect(page.getByRole('region', { name: '多目标任务' })).toBeVisible({ timeout: 10_000 }),
  },
] as const;

for (const feature of featureFailures) {
  test(`${feature.name} chunk 失败后局部返回，刷新后可以恢复`, async ({ page }) => {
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

    await feature.open(page);
    await expect(page.getByTestId(feature.errorTestId)).toBeVisible({ timeout: 10_000 });
    await expect(page.getByRole('alert')).toContainText('手动刷新');
    await page.getByRole('button', { name: '返回工作区' }).click();
    if (feature.name === '多目标任务') {
      await expect(page.getByTestId(feature.errorTestId)).toBeHidden();
      await expect(page.getByRole('region', { name: '多目标任务' })).toBeHidden();
    } else {
      await expect(page.getByTestId(feature.errorTestId)).toHaveCount(0);
    }

    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
    await feature.open(page);
    await feature.ready(page);
    expect(featureRequests).toBeGreaterThanOrEqual(2);
    expect(retriedFailedFeature).toBe(true);
  });
}
