/**
 * V01：图谱是第四个工作面，不是一个更花哨的资料卡。
 *
 * jsdom 已经验过组件怎么读三种投影；这里只验在真产物 + 真后端上，这一栏真的接上了：
 * 轨道那一格能进得去、页头/工具条说的是服务端的数、而且这一面不开输入区。
 */

import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.use({ viewport: { width: 1440, height: 900 } });
// 这条 spec 有 4 处 `expect.poll` + 多次鼠标拖拽，默认 30s 在全量跑（92 个 spec 串行、
// 共享后端已跑十几分钟）时不够 —— 单独跑 2.0s，全量跑会超 30s。
// 显式给 120s：不是掩盖问题，是承认「这条测试本身就要做很多事」。
test.setTimeout(120_000);

// 首次运行会先弹初始化弹窗挡住侧栏；以前这条文件靠字母序里更早的 spec 顺手建好作品，
// 单独跑就红（2026-11-23 补上自己的前置）。
test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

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

  // 共享 vault 里攒了很多资料，进连线前先适配一次：节点可能在上一步的缩放/平移后
  // 落在画布可视区之外（画布是 overflow:hidden，Playwright 滚不进来）。
  await face.getByRole('button', { name: '适配画布' }).click();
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

  await face.getByRole('button', { name: '适配画布' }).click();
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

/**
 * 2026-11-22 审计 P1-4：图谱缺「清单替代」，触屏目标 19–28px。
 *
 * `docs/FUTURE_WORK.md:46` 明文要求保留「图的清单替代」；PRODUCT.md 要求窄屏可读。
 * 画布本身是 `role="application"`，读屏与键盘用户需要一条不依赖空间位置的读法。
 */
test('图谱有清单视图：节点与关系都能按文字读，数量与服务端一致', async ({ page, request }) => {
  const config = await (await request.get('/api/config')).json();
  const projectId = config.story.projectId as string;
  const stamp = Date.now();
  const a = `清单甲-${stamp}`;
  const b = `清单乙-${stamp}`;
  const created = await Promise.all([a, b].map((name) => request.post(
    `/api/story/entities?project_id=${encodeURIComponent(projectId)}`,
    { data: { kind: 'character', name, summary: '清单视图验收' } },
  )));
  expect(created[0].status()).toBe(200);
  expect(created[1].status()).toBe(200);
  const [first, second] = await Promise.all(created.map((r) => r.json() as Promise<{ id: string }>));
  const relation = await request.post(`/api/story/relationships?project_id=${encodeURIComponent(projectId)}`, {
    data: { source_entity_id: first.id, target_entity_id: second.id, relation_type: 'friend' },
  });
  expect(relation.status()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '图谱' }).click();
  const face = page.getByRole('region', { name: '图谱工作面' });
  await expect(face).toBeVisible();

  // 切到清单视图。
  await face.getByRole('radio', { name: '清单' }).click();
  const list = face.getByTestId('graph-list');
  await expect(list).toBeVisible();

  // 节点表：两条新资料都在，且带类型。
  const nodes = list.getByTestId('graph-list-node');
  await expect(nodes.filter({ hasText: a })).toHaveCount(1);
  await expect(nodes.filter({ hasText: b })).toHaveCount(1);

  // 关系表：刚建的那条在，两端名字都在。
  const edges = list.getByTestId('graph-list-edge');
  await expect(edges.filter({ hasText: a }).filter({ hasText: b })).toHaveCount(1);

  // 数量与服务端投影一致（不是界面自己数的）。
  const graph = await (await request.get(`/api/story/graph?project_id=${encodeURIComponent(projectId)}`)).json() as {
    nodes: unknown[]; edges: unknown[];
  };
  await expect(nodes).toHaveCount(graph.nodes.length);
  await expect(edges).toHaveCount(graph.edges.length);

  // 清单里点一条节点，仍然能回到画布并选中它（清单不是第二套导航）。
  await nodes.filter({ hasText: a }).getByRole('button').click();
  await expect(face.getByRole('radio', { name: '画布' })).toHaveAttribute('aria-checked', 'true');
  await expect(face.getByRole('complementary', { name: '选中节点' })).toContainText(a);
});

test.describe('图谱触屏目标（390 coarse）', () => {
  // `pointer: coarse` 由 `hasTouch` 决定，不是视口宽度 —— 只设 viewport 量到的还是细指针。
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test('图谱触屏目标不小于 44px', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '图谱' }).click();
  const face = page.getByRole('region', { name: '图谱工作面' });
  await expect(face).toBeVisible();

  // 范围切换与视图切换：粗指针下都要 44px。
  expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
  for (const name of ['全项目', '按视角人物', '画布', '清单']) {
    const box = (await face.getByRole('radio', { name }).boundingBox())!;
    expect(box.height, `「${name}」只有 ${box.height}px`).toBeGreaterThanOrEqual(44);
  }
  });
});
