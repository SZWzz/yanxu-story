import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { selectAndSwitchProject } from './project-switcher';

test('直接关联、交付识别和蓝图异常状态在浅深色及窄窗口均可阅读', async ({ page, request }, info) => {
  await ensureExistingStoryWorkspace(request);
  const project = `reading-${Date.now()}`;
  const name = '灯塔来信';
  expect((await request.post('/api/story/projects', { data: { project_id: project, name } })).ok()).toBe(true);
  const ids: string[] = [];
  for (const entity of ['守灯人', '渡船人', '远方来客']) {
    const response = await request.post(`/api/story/entities?project_id=${project}`, { data: { kind: 'character', name: entity, summary: '界面验收用虚构资料' } });
    expect(response.ok()).toBe(true); ids.push((await response.json()).id);
  }
  expect((await request.post(`/api/story/relationships?project_id=${project}`, { data: { source_entity_id: ids[0], target_entity_id: ids[1], relation_type: 'friend' } })).ok()).toBe(true);
  for (const [i, title] of ['第一章 雾中的灯塔', '第二章 一封很长很长的来信'].entries()) {
    expect((await request.post(`/api/story/chapters?project_id=${project}`, { data: { title, note_path: `章节/${i + 1}.md`, content: `# ${title}\n灯塔在雾中。`, status: 'completed' } })).ok()).toBe(true);
  }
  const generated = await request.post(`/api/story/deliveries?project_id=${project}`, { data: { format: 'markdown' } });
  expect(generated.ok()).toBe(true);
  const artifact = await generated.json();
  // 仅此浏览器的展示夹具：覆盖异常 alignment，不伪造服务端采用或比较成功。
  await page.route('**/api/story/blueprints/chapters?*', async route => {
    const response = await route.fetch(); const body = await response.json();
    body.items = body.items.map((row: object, index: number) => ({ ...row, alignment: index === 0 ? 'external-change' : 'legacy' }));
    await route.fulfill({ response, json: body });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/');
  for (const theme of ['light', 'dark']) {
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeAttached();
    await page.getByRole('button', { name: '切换项目', exact: true }).click();
    await selectAndSwitchProject(page, name);
    await expect(page.getByTestId('workspace-status')).toContainText(project);
    const nav = page.getByRole('navigation', { name: '项目内容' });
    await nav.getByRole('button', { name: '图谱', exact: true }).click();
    const graph = page.getByRole('region', { name: '图谱工作面' });
    await graph.getByRole('button', { name: '守灯人', exact: true }).click();
    const unrelated = graph.getByRole('button', { name: '远方来客', exact: true }).locator('xpath=ancestor::*[contains(@class,"react-flow__node")][1]');
    const related = graph.getByRole('button', { name: '渡船人', exact: true }).first().locator('xpath=ancestor::*[contains(@class,"react-flow__node")][1]');
    await expect(unrelated).toHaveClass(/graph-node-muted/);
    await expect(related).not.toHaveClass(/graph-node-muted/);
    await page.screenshot({ path: info.outputPath(`graph-${theme}.png`) });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(async () => { await Promise.all(document.documentElement.getAnimations({ subtree: true }).map(animation => animation.finished.catch(() => undefined))); });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await expect(graph.getByRole('complementary', { name: '选中节点' })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`graph-narrow-${theme}.png`) });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await graph.getByRole('button', { name: /筛选/ }).click();
    await graph.getByRole('button', { name: '突出直接关联', exact: true }).click();
    await expect(unrelated).not.toHaveClass(/graph-node-muted/);
    await graph.getByRole('button', { name: '突出直接关联', exact: true }).click();
    await graph.getByRole('button', { name: '连接资料', exact: true }).click();
    await expect(graph.locator('.graph-node-muted')).toHaveCount(0);
    await nav.getByRole('button', { name: '交付', exact: true }).click();
    const row = page.getByTestId('delivery-artifact-row').first();
    await expect(row).toContainText(`${name} · 2 章`);
    await expect(row.locator('time')).toContainText(/\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}/);
    await expect(row.getByRole('link')).toHaveAttribute('href', new RegExp(`${artifact.id}/download\\?project_id=${project}`));
    await page.screenshot({ path: info.outputPath(`delivery-${theme}.png`) });
    await nav.getByRole('button', { name: '蓝图', exact: true }).click();
    const blueprint = page.getByTestId('blueprint-workspace');
    await expect(blueprint.getByText('需比较', { exact: true })).toBeVisible();
    await expect(blueprint.getByText('未采用', { exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`blueprint-${theme}.png`) });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(async () => { await Promise.all(document.documentElement.getAnimations({ subtree: true }).map(animation => animation.finished.catch(() => undefined))); });
    await blueprint.getByRole('button', { name: '章节目录', exact: true }).click();
    await expect(blueprint.getByText('需比较', { exact: true })).toBeVisible();
    await expect(blueprint.getByText('未采用', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: info.outputPath(`blueprint-narrow-${theme}.png`) });
    await nav.getByRole('button', { name: '交付', exact: true }).click();
    await expect(row).toContainText(`${name} · 2 章`);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: info.outputPath(`delivery-narrow-${theme}.png`) });
    await page.setViewportSize({ width: 1440, height: 1000 });
  }
});
