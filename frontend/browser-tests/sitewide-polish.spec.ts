import { expect, test, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});
import { selectAndSwitchProject } from './project-switcher';
import { expectAccessibleContrast, measureContrast } from './contrast';

async function navigate(page: Page, name: string) {
  await page.getByTestId('app-nav-rail').getByRole('button', { name, exact: true }).click();
}

test('读取失败可就地恢复，空图谱能进入资料库，重试不写项目数据', async ({ page, request }) => {
  const projectId = `recovery-polish-${Date.now()}`;
  const projectName = '恢复操作验证';
  expect((await request.post('/api/story/projects', { data: { project_id: projectId, name: projectName } })).ok()).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, projectName);
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);
  const writes: string[] = [];
  page.on('request', (event) => {
    if (event.method() !== 'GET' && event.url().includes('/api/')) writes.push(event.url());
  });
  let graphFailed = false;
  await page.route('**/api/story/graph?*', async (route) => {
    if (graphFailed) return route.continue();
    graphFailed = true;
    await route.fulfill({ status: 503, json: { detail: '暂时离线' } });
  });
  await navigate(page, '图谱');
  await expect(page.getByRole('alert')).toContainText('图谱读不到');
  await page.getByRole('button', { name: '重新读取图谱' }).click();
  await page.getByRole('button', { name: '前往故事资料' }).click();
  await expect(page.getByRole('region', { name: '资料库空状态' })).toBeVisible();

  let deliveryFailed = false;
  await page.route('**/api/story/deliveries/preview?*', async (route) => {
    if (deliveryFailed) return route.continue();
    deliveryFailed = true;
    await route.fulfill({ status: 503, json: { detail: '暂时离线' } });
  });
  await navigate(page, '交付');
  await expect(page.getByRole('alert')).toContainText('无法读取交付信息');
  await page.getByRole('button', { name: '重新加载交付信息' }).click();
  await expect(page.getByTestId('delivery-preflight')).toContainText('预检未通过');
  await expect(page.getByRole('button', { name: '生成交付文件' })).toBeDisabled();

  let catalogFailed = false;
  await page.route('**/api/story/projects', async (route) => {
    if (catalogFailed) return route.continue();
    catalogFailed = true;
    await route.fulfill({ status: 503, json: { detail: '暂时离线' } });
  });
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  const switcher = page.getByRole('dialog', { name: '项目切换器' });
  await expect(switcher.getByRole('alert')).toContainText('项目读不到');
  await switcher.getByRole('button', { name: '重新读取项目' }).click();
  await expect(switcher.getByRole('option', { name: projectName })).toBeVisible();
  await switcher.getByRole('button', { name: '关闭', exact: true }).click();
  expect(writes).toEqual([]);
});

test('减少动态效果偏好会让图谱缩放直接完成', async ({ page, request }) => {
  const projectId = `motion-polish-${Date.now()}`;
  const projectName = '图谱动态效果验证';
  expect((await request.post('/api/story/projects', { data: { project_id: projectId, name: projectName } })).ok()).toBe(true);
  expect((await request.post(`/api/story/entities?project_id=${projectId}`, { data: { kind: 'character', name: '示例人物' } })).ok()).toBe(true);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, projectName);
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);
  await navigate(page, '图谱');
  await expect(page.getByRole('button', { name: '示例人物', exact: true })).toBeVisible();
  const samples = await page.getByRole('button', { name: '放大图谱' }).evaluate(async (button) => {
    const viewport = document.querySelector('.react-flow__viewport')!;
    // Let the initial fit finish before measuring the explicit zoom action.
    for (let i = 0; i < 15; i += 1) await new Promise(requestAnimationFrame);
    const before = viewport.getAttribute('style');
    (button as HTMLButtonElement).click();
    const frames: (string | null)[] = [];
    for (let i = 0; i < 6; i += 1) {
      await new Promise(requestAnimationFrame);
      frames.push(viewport.getAttribute('style'));
    }
    return { before, frames };
  });
  expect(samples.frames.at(-1)).not.toBe(samples.before);
  expect(new Set(samples.frames.slice(2)).size).toBe(1);
});

test('手机放大文稿后的设置可点击，任务更多菜单可以用键盘操作', async ({ page, request }) => {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const title = `键盘菜单-${Date.now()}`;
  expect((await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).ok()).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await navigate(page, '文稿');
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  await navigate(page, '设置');
  const group = page.getByTestId('settings-page').getByRole('button', { name: /设置分组/ });
  await group.click();
  await page.getByRole('option', { name: /关于$/ }).click();
  await expect(page.getByTestId('about-panel')).toBeVisible();
  await page.getByRole('button', { name: '返回工作区', exact: true }).click();
  await navigate(page, '对话');
  await page.getByRole('button', { name: '展开任务侧栏' }).click();
  await page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: new RegExp(title) }).click();
  const trigger = page.getByRole('button', { name: '更多', exact: true });
  await trigger.focus();
  await trigger.press('ArrowDown');
  const menu = page.getByRole('menu', { name: '更多', exact: true });
  await expect(menu.getByRole('menuitem', { name: '技术诊断', exact: true })).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(menu.getByRole('menuitem', { name: '项目故事记忆', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(menu).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await trigger.press('ArrowUp');
  await expect(menu.getByRole('menuitem', { name: '项目故事记忆', exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(menu).toHaveCount(0);
  await page.getByRole('textbox', { name: '创作要求' }).click();
  await trigger.click();
  await page.getByRole('textbox', { name: '创作要求' }).click();
  await expect(menu).toHaveCount(0);
});

for (const theme of ['light', 'dark'] as const) {
  test(`${theme}：危险操作按钮在真实删除确认中保持文字可读`, async ({ page, request }) => {
    const projectId = `danger-contrast-${theme}-${Date.now()}`;
    const projectName = `删除确认对比度-${theme}`;
    const title = '第一章 潮线之外';
    expect((await request.post('/api/story/projects', { data: { project_id: projectId, name: projectName } })).ok()).toBe(true);
    expect((await request.post(`/api/story/chapters?project_id=${projectId}`, { data: {
      title, note_path: '章节/第一章.md', content: '海风吹过甲板。', status: 'drafting',
    } })).ok()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.goto('/');
    await page.getByRole('button', { name: '切换项目', exact: true }).click();
    await selectAndSwitchProject(page, projectName);
    await expect(page.getByTestId('workspace-status')).toContainText(projectId);
    await navigate(page, '蓝图');
    const blueprint = page.getByTestId('blueprint-workspace');
    await blueprint.getByRole('button', { name: `${title}的更多操作` }).click();
    await page.getByRole('menuitem', { name: '删除章节', exact: true }).click();
    const dialog = page.getByRole('alertdialog');
    const confirm = dialog.getByRole('button', { name: '确认删除章节', exact: true });
    await expect(confirm).toBeEnabled();
    expectAccessibleContrast(await measureContrast(confirm), `${theme} 删除确认按钮`);
    await dialog.getByRole('button', { name: '取消', exact: true }).click();
    await expect(blueprint.getByRole('button', { name: title, exact: true })).toBeVisible();
  });

  for (const width of [1440, 390]) {
    test(`${theme} ${width}：图谱继承主题、详情完整可读、筛选可恢复`, async ({ page, request }, info) => {
      const projectId = `graph-polish-${theme}-${width}-${Date.now()}`;
      const projectName = `图谱精修-${theme}-${width}`;
      expect((await request.post('/api/story/projects', { data: { project_id: projectId, name: projectName } })).ok()).toBe(true);
      const longName = '北境档案馆第七任守卷人兼远航船队历史见证者ArchiveKeeperOfTheNorthernExpedition';
      for (const name of ['示例人物', longName]) {
        expect((await request.post(`/api/story/entities?project_id=${projectId}`, { data: { kind: 'character', name, summary: '' } })).ok()).toBe(true);
      }
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.goto('/');
      await page.getByRole('button', { name: '切换项目', exact: true }).click();
      await selectAndSwitchProject(page, projectName);
      await expect(page.getByTestId('workspace-status')).toContainText(projectId);
      await navigate(page, '图谱');
      const graph = page.getByRole('region', { name: '图谱工作面' });
      const node = graph.getByRole('button', { name: '示例人物', exact: true });
      await expect(node).toBeVisible();
      const canvas = graph.getByTestId('graph-canvas');
      // A nested third-party .light class used to reset the dark --surface token.
      const colors = await node.evaluate((element) => ({ surface: getComputedStyle(element).getPropertyValue('--surface').trim(), app: getComputedStyle(document.documentElement).getPropertyValue('--surface').trim() }));
      expect(colors.surface).toBe(colors.app);
      expectAccessibleContrast(await measureContrast(node), `${theme} 图谱节点`);
      expectAccessibleContrast(await measureContrast(graph.getByRole('button', { name: '适配画布' })), `${theme} 图谱缩放`);
      const longNode = graph.getByRole('button', { name: longName, exact: true });
      expect(await longNode.evaluate((element) => element.clientWidth)).toBeLessThanOrEqual(320);
      await longNode.click();
      const detail = graph.getByRole('complementary', { name: '选中节点' });
      const heading = detail.getByRole('heading', { name: longName, exact: true });
      await expect(heading).toBeVisible();
      expect(await heading.evaluate((element) => getComputedStyle(element).whiteSpace)).toBe('normal');
      if (width === 390) expect(Math.abs((await detail.boundingBox())!.width - (await canvas.boundingBox())!.width)).toBeLessThanOrEqual(1);
      await detail.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath(`graph-detail-${theme}-${width}.png`) });
      await detail.getByRole('button', { name: '关闭节点详情' }).click();
      await expect(detail).toHaveCount(0);
      await expect(graph.getByRole('button', { name: longName, exact: true })).toBeFocused();
      await graph.getByRole('searchbox', { name: '搜索节点' }).fill('未命中的资料');
      await graph.getByRole('button', { name: '清除图谱筛选' }).click();
      await expect(node).toBeVisible();
      await expect(graph.getByRole('searchbox', { name: '搜索节点' })).toHaveValue('');
    });

    test(`${theme} ${width}：交付格式保持紧凑、长文件名和下载入口可读`, async ({ page }, info) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.emulateMedia({ reducedMotion: 'reduce' });
      // A list-only layout fixture; actual creation and downloads have delivery-face coverage.
      await page.route('**/api/story/deliveries?*', (route) => route.fulfill({ json: { deliveries: [{
        project_id: new URL(route.request().url()).searchParams.get('project_id'),
        id: 'layout-artifact', format: 'markdown', status: 'generated', created_at: '2026-11-06T01:00:00Z',
        file_name: '远航手稿与未曾说出口的名字ArchiveOfTheNorthernExpedition最终审定版.md', byte_size: 42000,
      }] } }));
      await page.goto('/');
      await expect(page.getByTestId('workspace-status')).toBeVisible();
      await navigate(page, '交付');
      const delivery = page.getByTestId('delivery-panel');
      const format = delivery.getByRole('button', { name: /交付格式/ });
      await expect(format).toBeVisible();
      expect.soft((await format.boundingBox())!.width).toBeLessThanOrEqual(150);
      const row = delivery.getByTestId('delivery-artifact-row');
      await expect(row).toBeVisible();
      const name = row.getByText('远航手稿与未曾说出口的名字ArchiveOfTheNorthernExpedition最终审定版.md', { exact: true });
      expect.soft((await name.boundingBox())!.width).toBeGreaterThanOrEqual(100);
      expect.soft(await row.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
      const download = row.getByRole('link', { name: /下载/ });
      await expect(download).toBeVisible();
      expect((await download.boundingBox())!.x + (await download.boundingBox())!.width).toBeLessThanOrEqual(width);
      await row.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath(`delivery-${theme}-${width}.png`) });
    });
  }
}
