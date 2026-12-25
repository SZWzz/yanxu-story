import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { selectAndSwitchProject } from './project-switcher';

const longName = '远方来客与旧灯塔之间那一段需要完整核对的漫长往事';

async function projectFixture(request: APIRequestContext, suffix: string) {
  await ensureExistingStoryWorkspace(request);
  const id = `continuity-${suffix}-${Date.now()}`;
  const name = `灯塔连续性-${suffix}`;
  expect((await request.post('/api/story/projects', { data: { project_id: id, name } })).ok()).toBe(true);
  const ids: string[] = [];
  for (const name of ['守灯人', '渡船人', longName]) {
    const response = await request.post(`/api/story/entities?project_id=${id}`, { data: { kind: 'character', name, summary: '临时界面验收资料' } });
    expect(response.ok()).toBe(true); ids.push((await response.json()).id);
  }
  expect((await request.post(`/api/story/relationships?project_id=${id}`, { data: { source_entity_id: ids[0], target_entity_id: ids[1], relation_type: 'friend' } })).ok()).toBe(true);
  return { id, name };
}

async function selectProject(page: Page, name: string) {
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, name);
}

async function settleGraph(page: Page) {
  let previous: string | null = null;
  let stable = 0;
  await expect.poll(async () => {
    const style = await page.locator('.react-flow__viewport').getAttribute('style');
    stable = style === previous ? stable + 1 : 0; previous = style;
    return stable;
  }, { intervals: [80] }).toBeGreaterThanOrEqual(2);
}

async function settleLayout(page: Page) {
  await page.evaluate(async () => { await Promise.all(document.documentElement.getAnimations({ subtree: true }).map(animation => animation.finished.catch(() => undefined))); });
}

test('无位置记录时直接换作品，刷新恢复该作品且不自动创建任务', async ({ page, request }) => {
  const project = await projectFixture(request, 'restore');
  const writes: string[] = [];
  page.on('request', req => {
    if (req.method() !== 'GET' && req.url().includes('/api/') && !req.url().includes('/api/story/model-settings/models')) {
      writes.push(req.url());
    }
  });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeAttached();
  expect(await page.evaluate(() => localStorage.getItem('storyide:workspace-location'))).toBeNull();
  await selectProject(page, project.name);
  await expect(page.getByTestId('workspace-status')).toContainText(project.id);
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('storyide:workspace-location') ?? 'null')?.projectId)).toBe(project.id);
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toContainText(project.id);
  await expect(page.getByTestId('composer')).toBeVisible();
  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '图谱', exact: true }).click();
  await expect(page.getByTestId('graph-summary')).toContainText(project.name);
  await page.reload();
  await expect(page.getByTestId('graph-summary')).toContainText(`${project.name} · 3 个节点`);
  expect(writes).toEqual([]);
});

for (const theme of ['light', 'dark']) {
  test(`${theme} 图谱缩窗后选中节点保持可读，微调尺寸不重置视口和手动布局`, async ({ page, request }, info) => {
    const project = await projectFixture(request, theme);
    await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto('/');
    await selectProject(page, project.name);
    const nav = page.getByRole('navigation', { name: '项目内容' });
    await nav.getByRole('button', { name: '图谱', exact: true }).click();
    const graph = page.getByRole('region', { name: '图谱工作面' });
    const target = graph.getByRole('button', { name: '守灯人', exact: true });
    await expect(target).toBeVisible();
    // 真实拖放记录一个手动位置；后续自动适配只能改变视口。
    const bounds = (await target.boundingBox())!;
    await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width / 2 + 36, bounds.y + bounds.height / 2 + 24, { steps: 6 });
    await page.mouse.up();
    await target.click();
    const layoutKey = `storyide:graph-layout:v1:${project.id}`;
    await expect.poll(() => page.evaluate(key => localStorage.getItem(key), layoutKey)).not.toBeNull();
    const savedPositions = await page.evaluate(key => localStorage.getItem(key), layoutKey);
    await graph.getByTestId('graph-canvas').hover();
    await page.mouse.wheel(0, 1600);
    await expect.poll(async () => (await target.boundingBox())!.height).toBeLessThan(15);
    await page.setViewportSize({ width: 390, height: 844 });
    await settleLayout(page);
    // 旧实现只看“还在画布里”，会把几像素的文字当作适配成功。
    await expect.poll(async () => (await target.boundingBox())!.height).toBeGreaterThanOrEqual(20);
    const canvas = (await graph.getByTestId('graph-canvas').boundingBox())!;
    const node = (await target.boundingBox())!;
    expect(node.x).toBeGreaterThanOrEqual(canvas.x);
    expect(node.x + node.width).toBeLessThanOrEqual(canvas.x + canvas.width);
    expect(node.y).toBeGreaterThanOrEqual(canvas.y);
    expect(node.y + node.height).toBeLessThanOrEqual(canvas.y + canvas.height);
    expect(await page.evaluate(key => localStorage.getItem(key), layoutKey)).toBe(savedPositions);
    await page.screenshot({ path: info.outputPath(`graph-auto-fit-${theme}.png`) });
    await settleGraph(page);
    const viewport = graph.locator('.react-flow__viewport');
    const transform = await viewport.getAttribute('style');
    await page.setViewportSize({ width: 400, height: 844 });
    await settleLayout(page);
    await expect(viewport).toHaveAttribute('style', transform!);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await settleLayout(page);
    await expect.poll(async () => (await target.boundingBox())!.height).toBeGreaterThanOrEqual(20);
    expect(await page.evaluate(key => localStorage.getItem(key), layoutKey)).toBe(savedPositions);
    await graph.getByRole('searchbox', { name: '搜索节点' }).fill(longName);
    const longTarget = graph.locator('.react-flow__node').getByRole('button', { name: longName, exact: true });
    await longTarget.click();
    await page.setViewportSize({ width: 390, height: 844 });
    await settleLayout(page);
    await settleGraph(page);
    const longCanvas = (await graph.getByTestId('graph-canvas').boundingBox())!;
    const longNode = (await longTarget.boundingBox())!;
    expect(longNode.x).toBeGreaterThanOrEqual(longCanvas.x);
    expect(longNode.x + longNode.width).toBeLessThanOrEqual(longCanvas.x + longCanvas.width);
    expect(longNode.height).toBeGreaterThanOrEqual(20);
    await page.screenshot({ path: info.outputPath(`graph-auto-fit-long-${theme}.png`) });
  });
}
