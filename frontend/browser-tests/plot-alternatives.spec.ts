import { expect, test } from '@playwright/test';
import { createServer } from 'node:http';
import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';

test('从一场试两种写法，保留和预览不改图，明确导入后只带一条路线回草稿', async ({ page }, info) => {
  test.setTimeout(90_000);
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  try {
    const { api } = backend;
    const pid = (await (await api.get('/api/config')).json()).story.projectId;
    const write = async (path: string, data: object) => {
      const response = await api.post('/api/story/' + path, { data, params: { project_id: pid } });
      expect(response.status(), await response.text()).toBe(200);
      return response.json();
    };
    const chapter = await write('chapters', {
      note_path: '章节/01.md', title: '第一章 晚饭', content: '她等到饭菜凉了。', status: 'drafting',
    });
    const scope = 'chapter:' + chapter.id;
    const readChapter = async () => (await api.get('/api/story/blueprints/current', { params: { scope_key: scope, project_id: pid } })).json();
    const current = await readChapter();
    const bp = await write('blueprints/drafts', {
      scope_key: scope, content: { kind: 'chapter', title: chapter.title, purpose: '谁先开口',
        scene_beats: [{ id: 'old', title: '原来的开头', beat_kind: 'scene' }] },
      base_content_hash: current.content_hash, base_adopted_revision_id: null, base_book_revision_id: null,
      operation_id: 'save-blueprint',
    });
    await write('blueprints/adopt', {
      draft_id: bp.draft_id, expected_draft_revision: bp.revision, expected_current_hash: current.content_hash,
      expected_adopted_revision_id: null, operation_id: 'adopt-blueprint',
    });
    const baseline = await readChapter();
    const graph = await write('plot-graphs', {
      chapter_id: chapter.id, title: '晚饭', operation_id: 'g-' + chapter.id,
      content: {
        nodes: [{ id: 'start', title: '放下包' }, { id: 'change', title: '看表' }, { id: 'join', title: '汽笛响了' }],
        routes: [{ id: 'main', title: '主线', node_ids: ['start', 'change', 'join'] }],
        edges: [], selected_route_id: 'main',
      },
    });
    const readGraph = async () => (await api.get('/api/story/plot-graphs/' + graph.id, { params: { project_id: pid } })).json();
    const original = await readGraph();
    await page.setViewportSize({ width: 1440, height: 950 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '剧情图', exact: true }).click();
    const plot = page.getByTestId('plot-workspace');
    await plot.getByRole('button', { name: '第 2 场 · 看表', exact: true }).click();
    const fork = plot.getByRole('button', { name: '换个走向', exact: true });
    await fork.click();
    const panel = plot.getByRole('region', { name: '换个走向' });
    await expect(panel.getByRole('combobox', { name: '接回哪一场' })).toHaveValue('join');
    await panel.getByText('我有几种想法', { exact: true }).click();
    await panel.getByRole('textbox', { name: '每行写一种走向' }).fill('替他添饭\n把信压在碗底');
    await panel.getByRole('combobox', { name: '推演来源' }).selectOption('template');
    await panel.getByRole('button', { name: '试试不同写法' }).click();
    const compare = panel.getByTestId('plot-comparison');
    await expect(compare.getByText('放下包', { exact: true })).toHaveCount(1);
    await expect(compare.getByText('汽笛响了', { exact: true })).toHaveCount(1);
    await expect(compare.getByRole('article')).toHaveCount(2);
    const alternate = compare.getByRole('article').first();
    await alternate.getByRole('button', { name: '留作备选' }).click();
    await expect(alternate.getByRole('button', { name: '取消保留' })).toBeVisible();
    for (const width of [1440, 1280, 768, 390]) {
      await page.setViewportSize({ width, height: 950 });
      await expect(compare).toBeVisible();
      const switcher = compare.getByRole('group', { name: '切换走向' });
      if (await switcher.isVisible()) {
        const button = switcher.getByRole('button', { name: /看「把信/ });
        await button.press('Enter');
        await expect(button).toHaveAttribute('aria-pressed', 'true');
        await expect(compare.getByRole('article')).toHaveCount(1);
      } else {
        await expect(compare.getByRole('article')).toHaveCount(2);
      }
      await compare.scrollIntoViewIfNeeded();
      expect(await compare.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      await page.screenshot({ path: info.outputPath('plot-alternatives-' + width + '.png') });
    }
    await page.setViewportSize({ width: 1440, height: 950 });
    await panel.getByRole('button', { name: '结束对照' }).click();
    await expect(fork).toBeFocused();
    expect(await readGraph()).toEqual(original);
    await fork.click();
    await panel.getByRole('button', { name: '以前的走向' }).click();
    await panel.getByRole('button', { name: /已保留 ·/ }).click();
    await expect(alternate.getByRole('button', { name: '取消保留' })).toBeVisible();
    await panel.getByRole('button', { name: /放进剧情图 · 2/ }).click();
    const confirm = panel.getByRole('button', { name: '确认新增路线' });
    await expect(confirm).toBeVisible();
    expect(await readGraph()).toEqual(original);
    await confirm.click();
    await plot.getByRole('button', { name: '对照走向', exact: true }).click();
    const saved = await readGraph();
    expect(saved.revision).toBe(original.revision + 1);
    expect(saved.selected_route_id).toBe('main');
    expect(saved.routes).toHaveLength(3);
    expect(saved.routes[0]).toEqual(original.routes[0]);
    for (const row of saved.routes.slice(1)) {
      expect(row.node_ids).toEqual(['start', expect.any(String), 'join']);
      expect(row.node_ids[1]).not.toBe('change');
    }
    const route = plot.getByTestId('plot-comparison').getByRole('article').first();
    await route.getByRole('button', { name: '带回章节构思' }).click();
    await expect(route.getByText('新草稿 · 4 场')).toBeVisible();
    await route.getByRole('button', { name: '替换原有场景' }).click();
    await expect(route.getByText('新草稿 · 3 场')).toBeVisible();
    await route.getByRole('button', { name: '另存章节草稿' }).click();
    await expect(route.getByText(/已保存为独立蓝图副本/)).toBeVisible();
    expect(await readGraph()).toEqual(saved);
    expect((await readChapter()).content_hash).toBe(baseline.content_hash);
  } finally { await backend.stop(); }
});

test.describe('无图时先看文字', () => {
  test.use({ hasTouch: true, colorScheme: 'dark', viewport: { width: 390, height: 844 } });

  test('深色触屏上先看三种模板，退出或取消均不建图，明确同意后才生成工作图', async ({ page }, info) => {
    const socket = createServer();
    const port = await listen(socket);
    await new Promise<void>(resolve => socket.close(() => resolve()));
    const backend = await startIsolatedBackend(port);
    try {
      const { api } = backend;
      const project = (await (await api.get('/api/config')).json()).story.projectId;
      const response = await api.post('/api/story/chapters', { params: { project_id: project }, data: {
        note_path: '章节/01.md', title: '第一章 客人', content: '他来得很晚。', status: 'drafting',
      } });
      expect(response.status(), await response.text()).toBe(200);
      const chapter = await response.json();
      const list = async () => (await (await api.get('/api/story/plot-graphs', {
        params: { project_id: project, chapter_id: chapter.id },
      })).json()).items;
      await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
      await page.goto(backend.origin);
      await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
      await page.getByTestId('app-nav-rail').getByRole('button', { name: '剧情图', exact: true }).tap();
      const plot = page.getByTestId('plot-workspace');
      const button = (name: string) => plot.getByRole('button', { name, exact: true });
      await button('换个走向').tap();
      await plot.getByRole('combobox', { name: '推演来源' }).selectOption('template');
      await button('试试不同写法').tap();
      await plot.getByRole('button', { name: '看「留一点空白」' }).tap();
      await expect(plot.getByRole('heading', { name: '留一点空白' })).toBeVisible();
      const compare = plot.getByTestId('plot-comparison');
      await expect(compare.getByText('汇合')).toHaveCount(0);
      await compare.scrollIntoViewIfNeeded();
      expect(await plot.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      await page.screenshot({ path: info.outputPath('plot-alternatives-dark-touch.png') });
      await button('收起走向').tap();
      expect(await list()).toHaveLength(0);
      await button('换个走向').tap();
      await button('放进剧情图 · 3 条备选').tap();
      const preview = plot.getByRole('region', { name: '新增路线预览' });
      await preview.getByRole('button', { name: '取消' }).tap();
      expect(await list()).toHaveLength(0);
      await button('放进剧情图 · 3 条备选').tap();
      await preview.getByRole('button', { name: '确认新增路线' }).tap();
      await expect(button('对照走向')).toBeVisible({ timeout: 10_000 });
      const graphs = await list();
      expect(graphs).toHaveLength(1);
      const graph = await (await api.get('/api/story/plot-graphs/' + graphs[0].id, { params: { project_id: project } })).json();
      expect(graph.routes).toHaveLength(4);
      expect(graph.selected_route_id).toEqual(graph.routes[0].id);
      expect(graph.routes[0].node_ids).toEqual([]);
      await button('对照走向').tap();
      await button('看「留一点空白」').tap();
      await button('选用这条路线').tap();
      await expect(plot.getByRole('button', { name: '第 1 场 · 留一点空白' })).toBeVisible();
      await expect.poll(async () => (await (await api.get('/api/story/plot-graphs/' + graph.id, {
        params: { project_id: project },
      })).json()).selected_route_id).toEqual(graph.routes[2].id);
    } finally { await backend.stop(); }
  });
});
