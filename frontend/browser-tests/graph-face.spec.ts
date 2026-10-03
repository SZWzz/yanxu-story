/**
 * V01：图谱是第四个工作面，不是一个更花哨的资料卡。
 *
 * jsdom 已经验过组件怎么读三种投影；这里只验在真产物 + 真后端上，这一栏真的接上了：
 * 轨道那一格能进得去、页头/工具条说的是服务端的数、而且这一面不开输入区。
 */

import { expect, test } from '@playwright/test';

test.use({ viewport: { width: 1440, height: 900 } });

test('图谱工作面从轨道进入，读全项目图，并且不带输入区', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });

  const workspace = page.getByRole('navigation', { name: '项目内容' });
  await workspace.getByRole('button', { name: '图谱' }).click();
  await expect(workspace.getByRole('button', { name: '图谱' })).toHaveAttribute('aria-pressed', 'true');

  const face = page.getByRole('region', { name: '图谱工作面' });
  await expect(face).toBeVisible();
  await expect(face.getByRole('heading', { level: 1, name: '图谱' })).toBeVisible();
  await expect(face.getByRole('tablist', { name: '图谱范围' })).toBeVisible();
  await expect(face.getByRole('tab', { name: '全项目' })).toHaveAttribute('aria-selected', 'true');
  await expect(face.getByText('节点上限 100 · 边上限 200 只在焦点图生效；全量图不分页')).toBeVisible();

  // 页头上的数与服务端这一次的响应一致，不是写死的。
  const summary = await face.getByTestId('graph-summary').textContent();
  const config = await (await request.get('/api/config')).json();
  const graph = await (await request.get(
    `/api/story/graph?project_id=${encodeURIComponent(config.story.projectId)}`,
  )).json();
  expect(summary).toContain(`${graph.nodes.length} 个节点 · ${graph.edges.length} 条关系 · 全项目`);

  // 图谱是整块工作面：在这里没有可写正文的地方（写小说不在图谱上发生）。
  await expect(page.getByRole('button', { name: '发送' })).toHaveCount(0);

  // 回得去：切换目的地不应该把作者困在图谱里。
  await workspace.getByRole('button', { name: '故事资料' }).click();
  await expect(page.getByRole('region', { name: '图谱工作面' })).toHaveCount(0);
});
