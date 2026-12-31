import { expect, test, type Locator } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { selectAndSwitchProject } from './project-switcher';

async function touchSize(control: Locator, label: string) {
  await expect(control).toBeVisible();
  const box = (await control.boundingBox())!;
  expect(box.height, `${label}高度`).toBeGreaterThanOrEqual(44);
  expect(box.width, `${label}宽度`).toBeGreaterThanOrEqual(44);
}

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

test.describe('全工作面触屏基线', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  for (const theme of ['light', 'dark']) {
    test(`${theme} 共享主操作和下拉选项可点按且不溢出`, async ({ page }, info) => {
      await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.goto('/');
      const nav = page.getByRole('navigation', { name: '项目内容' });
      await nav.getByRole('button', { name: '交付', exact: true }).tap();
      const delivery = page.getByTestId('delivery-panel');
      await touchSize(delivery.getByRole('button', { name: '生成交付文件', exact: true }), '交付主操作');
      const format = delivery.getByRole('button', { name: '交付格式' });
      await touchSize(format, '交付格式');
      await format.tap();
      await touchSize(page.getByRole('option', { name: 'html', exact: true }), '格式菜单选项');
      await page.getByRole('option', { name: 'html', exact: true }).tap();
      await nav.getByRole('button', { name: '蓝图', exact: true }).tap();
      const blueprint = page.getByTestId('blueprint-workspace');
      await blueprint.getByRole('button', { name: '章节目录', exact: true }).tap();
      await blueprint.getByRole('button', { name: '新建章节', exact: true }).tap();
      await touchSize(blueprint.getByRole('button', { name: '新建章节并打开蓝图', exact: true }), '蓝图主操作');
      await touchSize(blueprint.getByRole('textbox', { name: '新建章节标题', exact: true }), '章节标题输入');
      await page.screenshot({ path: info.outputPath(`touch-blueprint-${theme}.png`) });
      await page.getByRole('complementary', { name: '全局导航' }).getByRole('button', { name: '设置', exact: true }).tap();
      const settings = page.getByTestId('settings-page');
      const group = settings.getByRole('button', { name: '设置分组' });
      await touchSize(group, '设置分组');
      await group.tap();
      await touchSize(page.getByRole('option', { name: /知识检索与工具选择/ }), '设置分组菜单');
      await page.getByRole('option', { name: /知识检索与工具选择/ }).tap();
      await expect(settings.getByText('检索策略', { exact: true })).toBeVisible();
      await page.screenshot({ path: info.outputPath(`touch-settings-${theme}.png`) });
      await settings.getByRole('button', { name: '高级检索设置', exact: true }).tap();
      const agentic = settings.getByRole('region', { name: 'AI 检索', exact: true }).getByRole('textbox', { name: '服务地址（Base URL）', exact: true });
      await agentic.scrollIntoViewIfNeeded();
      await touchSize(agentic, '辅助模型地址');
      await page.screenshot({ path: info.outputPath(`touch-advanced-${theme}.png`) });
      const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
      await nav.getByRole('button', { name: '对话', exact: true }).tap();
      if (await expand.isVisible()) await expand.tap();
      const sidebar = page.getByRole('complementary', { name: '项目与创作任务' });
      await sidebar.getByRole('button', { name: '筛选对话状态', exact: true }).tap();
      const filter = sidebar.getByRole('combobox', { name: '任务归档筛选' });
      await touchSize(filter, '对话归档筛选');
      const filterBox = (await filter.boundingBox())!;
      const tasksBox = (await sidebar.getByRole('navigation', { name: '当前项目的创作任务' }).boundingBox())!;
      expect(tasksBox.y).toBeGreaterThanOrEqual(filterBox.y + filterBox.height);
      await page.getByRole('button', { name: '搜索对话', exact: true }).tap();
      const search = sidebar.getByRole('searchbox', { name: '搜索对话' });
      await touchSize(page.locator('#sidebar-search-control'), '对话搜索区域');
      await expect(search).toBeFocused();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    });
  }
});


test('浅深色对话搜索焦点使用墨青色，桌面控件保持紧凑', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  for (const theme of ['light', 'dark']) {
    await page.goto('/');
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('app-nav-rail')).toBeVisible();
    const convNav = page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '对话', exact: true });
    // 上一主题结束在交付页。主动选择对话，防止刷新后的异步位置恢复抢走焦点。
    await convNav.click();
    await expect(convNav).toHaveAttribute('aria-pressed', 'true');
    const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
    if (await expand.isVisible()) await expand.click();
    await page.getByRole('button', { name: '搜索对话', exact: true }).click();
    await page.keyboard.press('Tab');
    await page.getByRole('searchbox', { name: '搜索对话', exact: true }).focus();
    const sample = await page.locator('#sidebar-search-control').evaluate(el => {
      const style = getComputedStyle(el);
      return {
        focused: el.matches(':focus-within'),
        color: style.getPropertyValue('--tw-ring-color').trim() || style.getPropertyValue('--tw-inset-ring-color').trim(),
        accent: style.getPropertyValue('--accent').trim(),
      };
    });
    expect(sample.focused).toBe(true);
    expect(sample.color).toBe(sample.accent);
    await page.screenshot({ path: info.outputPath(`search-focus-${theme}.png`) });
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '交付', exact: true }).click();
    expect((await page.getByRole('button', { name: '生成交付文件', exact: true }).boundingBox())!.height).toBe(32);
  }
});


test('刷新恢复目标会话、主动导航取消迟到恢复，目录错误可以就地重试', async ({ page, request }) => {
  const project = `ui-finish-${Date.now()}`;
  const name = '灯塔写作进度';
  expect((await request.post('/api/story/projects', { data: { project_id: project, name } })).ok()).toBe(true);
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title: '正在写的一章' } });
  expect(created.ok()).toBe(true);
  const session = await created.json();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, name);
  const sidebar = page.getByRole('complementary', { name: '项目与创作任务' });
  const row = sidebar.getByTestId('sidebar-task-select').filter({ hasText: '正在写的一章' });
  await row.click();
  await expect(row).toHaveAttribute('aria-current', 'true');
  const writes: string[] = [];
  page.on('request', req => { if (req.method() !== 'GET' && req.url().includes('/api/')) writes.push(req.url()); });
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toContainText(project);
  await expect(row).toHaveAttribute('aria-current', 'true');
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('storyide:workspace-location') ?? 'null')?.sessionId)).toBe(session.id);

  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  let block = true;
  let reached = false;
  let failOnce = false;
  await page.route('**/api/agent/sessions?*', async route => {
    if (new URL(route.request().url()).searchParams.get('project_id') === project) {
      if (failOnce) { failOnce = false; await route.fulfill({ status: 503, json: { detail: '目录暂时不可用' } }); return; }
      if (block) { reached = true; await gate; }
    }
    await route.continue();
  });
  try {
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('workspace-status')).toContainText(project);
    await expect.poll(() => reached).toBe(true);
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '故事资料', exact: true }).click();
    const response = page.waitForResponse(res => res.url().includes('/api/agent/sessions?') && new URL(res.url()).searchParams.get('project_id') === project);
    block = false; release(); await response;
    await expect(page.getByRole('button', { name: '故事资料', exact: true })).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '对话', exact: true }).click();
    await expect(row).toBeVisible();
    await expect(row).not.toHaveAttribute('aria-current', 'true');
    failOnce = true;
    await page.reload();
    await expect(page.getByRole('button', { name: '重新读取对话', exact: true })).toBeVisible();
    await page.getByRole('button', { name: '重新读取对话', exact: true }).click();
    await expect(row).toBeVisible();
    await expect(page.getByRole('button', { name: '重新读取对话', exact: true })).toHaveCount(0);
    expect(writes).toEqual([]);
  } finally { release(); }
});
