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
  await expect(face.getByRole('radiogroup', { name: '图谱范围' })).toBeVisible();
  await expect(face.getByRole('radio', { name: '全项目' })).toHaveAttribute('aria-checked', 'true');
  // UI-10：作者文案只陈述当前视图的显示上限（数字来自服务端），不再说内部实现。
  await expect(face.getByText('当前视图最多显示 100 个节点、200 条边。')).toBeVisible();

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

test('画布支持拖动摆放、缩放平移，并能手动保存资料关系', async ({ page, request }) => {
  const config = await (await request.get('/api/config')).json();
  const projectId = config.story.projectId as string;
  const stamp = Date.now();
  const sourceName = `画布起点-${stamp}`;
  const targetName = `画布目标-${stamp}`;
  const createEntity = (name: string) => request.post(
    `/api/story/entities?project_id=${encodeURIComponent(projectId)}`,
    { data: { kind: 'character', name, summary: '画布交互验收资料' } },
  );
  const [sourceResponse, targetResponse] = await Promise.all([
    createEntity(sourceName),
    createEntity(targetName),
  ]);
  expect(sourceResponse.status()).toBe(200);
  expect(targetResponse.status()).toBe(200);
  const sourceRecord = await sourceResponse.json() as { id: string };
  const targetRecord = await targetResponse.json() as { id: string };

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  const workspace = page.getByRole('navigation', { name: '项目内容' });
  await workspace.getByRole('button', { name: '图谱' }).click();
  const face = page.getByRole('region', { name: '图谱工作面' });
  await expect(face.getByRole('button', { name: sourceName, exact: true })).toBeVisible();
  await expect(face.getByRole('button', { name: targetName, exact: true })).toBeVisible();

  const viewport = face.locator('.react-flow__viewport');
  const initialZoom = await viewport.getAttribute('style');
  await face.getByRole('button', { name: '放大图谱' }).click();
  await expect.poll(() => viewport.getAttribute('style')).not.toBe(initialZoom);

  const canvas = face.getByTestId('graph-canvas');
  const canvasBox = await canvas.boundingBox();
  expect(canvasBox).not.toBeNull();
  const panStart = { x: canvasBox!.x + canvasBox!.width - 28, y: canvasBox!.y + canvasBox!.height - 82 };
  const beforePan = await viewport.getAttribute('style');
  await page.mouse.move(panStart.x, panStart.y);
  await page.mouse.down();
  await page.mouse.move(panStart.x - 46, panStart.y - 32, { steps: 5 });
  await page.mouse.up();
  await expect.poll(() => viewport.getAttribute('style')).not.toBe(beforePan);

  const sourceButton = face.getByRole('button', { name: sourceName, exact: true });
  await face.getByRole('button', { name: '连接资料' }).click();
  await face.getByRole('button', { name: /画布关系类型/ }).click();
  await page.getByRole('option', { name: '朋友' }).click();
  await sourceButton.click();
  await expect(face.getByText(`已选起点：${sourceName}。再选一份资料作为目标。`)).toBeVisible();
  await face.getByRole('button', { name: targetName, exact: true }).click();
  await expect(face.getByText('关系已保存，正在更新图谱。')).toBeVisible();
  await expect.poll(async () => {
    const result = await (await request.get(
      `/api/story/graph?project_id=${encodeURIComponent(projectId)}`,
    )).json();
    return result.edges.some((edge: { source: string; target: string; type: string }) =>
      edge.source === sourceRecord.id && edge.target === targetRecord.id && edge.type === 'friend');
  }).toBe(true);

  const sourceNode = sourceButton.locator('xpath=../..');
  const beforeNodeDrag = await sourceNode.getAttribute('style');
  const sourceBox = await sourceButton.boundingBox();
  expect(sourceBox).not.toBeNull();
  await page.mouse.move(sourceBox!.x + sourceBox!.width / 2, sourceBox!.y + sourceBox!.height / 2);
  await page.mouse.down();
  await page.mouse.move(sourceBox!.x + sourceBox!.width / 2 + 72, sourceBox!.y + sourceBox!.height / 2 + 48, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => sourceNode.getAttribute('style')).not.toBe(beforeNodeDrag);
  const savedPositions = await page.evaluate((key) => localStorage.getItem(key), `storyide:graph-layout:v1:${projectId}`);
  expect(JSON.parse(savedPositions ?? '{}')[`entity:${sourceRecord.id}`]).toMatchObject({ x: expect.any(Number), y: expect.any(Number) });
});
