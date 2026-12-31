import { expect, test, type Page, type TestInfo } from '@playwright/test';
import { createServer, type Server } from 'node:http';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { listen, localWriter } from './plotWriter';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { startIsolatedBackend, startStubProvider } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

const title = '第一章 渡口';
const sessionTitle = '渡口章任务';
const original = '# 第一章 渡口\n\n她等在岸边。';
const edited = '改从水下潜入渡船';
const draft = '她屏住呼吸，潜入渡船下的暗流。';

async function freePort() {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  return port;
}

async function selectTask(page: Page) {
  await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
  const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
  if (await expand.isVisible()) await expand.click();
  await fillSidebarSearch(page, sessionTitle);
  await page.locator('#sidebar-task-list li').filter({ hasText: sessionTitle }).getByTestId('sidebar-task-select').click();
}

async function expectPlotModule(page: Page) {
  const dock = page.getByRole('region', { name: '剧情图（右侧停靠）', exact: true });
  await expect(page.getByRole('tab', { name: '剧情图', exact: true })).toHaveAttribute('aria-selected', 'true');
  await expect(dock.getByTestId('plot-module')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('blueprint-workspace')).toBeHidden();
}

test('左侧独立剧情图入口直接打开全屏模块', async ({ page, request }, info) => {
  await ensureExistingStoryWorkspace(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
  const entry = page.getByTestId('app-nav-rail').getByRole('button', { name: '剧情图', exact: true });
  await expect(entry).toBeVisible();
  await entry.click();
  await expect(entry).toHaveAttribute('aria-pressed', 'true');
  const main = page.getByRole('region', { name: '当前任务对话' });
  await expect(main.getByTestId('plot-module')).toBeVisible();
  await expect(page.getByRole('region', { name: '剧情图（右侧停靠）' })).toBeHidden();
  await expect(page.getByTestId('blueprint-workspace')).toBeHidden();
  await expect(main.getByText('读取章节…')).toBeHidden();
  await page.screenshot({ path: info.outputPath('standalone-plot-module.png') });
});

test('蓝图 → 自动打开剧情编排 → 修改保存 → 卡片恢复 → 作者确认 → 正文待应用',
  async ({ page }, info) => draftAndReview(page, info, false));

test('续写返回整章时，认可只定位草稿，确认后仅替换整章一次',
  async ({ page }, info) => draftAndReview(page, info, true));

async function draftAndReview(page: Page, info: TestInfo, restart: boolean) {
  test.setTimeout(180_000);
  const backend = await startIsolatedBackend(await freePort());
  let provider: Server | undefined;
  try {
    const { api } = backend;
    const pid = (await (await api.get('/api/config')).json()).story.projectId;
    const post = async (path: string, data: object) => {
      const response = await api.post('/api/' + path + '?project_id=' + pid, { data });
      expect(response.status(), await response.text()).toBe(200);
      return response.json();
    };
    const prologue = '她在码头拿到了妹妹的旧船票。';
    await post('story/chapters', { note_path: '章节/0.md', title: '序章 船票', content: prologue, status: 'drafting' });
    const chapter = await post('story/chapters', { note_path: '章节/1.md', title, content: original, status: 'drafting' });
    const scope = 'chapter:' + chapter.id;
    const current = await (await api.get('/api/story/blueprints/current', { params: { scope_key: scope, project_id: pid } })).json();
    const bp = await post('story/blueprints/drafts', {
      scope_key: scope, content: { kind: 'chapter', title, purpose: '登船寻人' },
      base_content_hash: current.content_hash, base_adopted_revision_id: null, base_book_revision_id: null,
      operation_id: 'save-blueprint',
    });
    await post('story/blueprints/adopt', {
      draft_id: bp.draft_id, expected_draft_revision: bp.revision, expected_current_hash: current.content_hash,
      expected_adopted_revision_id: null, operation_id: 'adopt-blueprint',
    });
    const chapterText = '# ' + title + '\n\n' + draft;
    const delivery = '以下是第一章按第 4 版剧情起的正文草稿（整章重起、不写入、不暂存）。\n\n---\n\n'
      + chapterText + '\n\n---\n\n**交付说明**\n\n- 未写入。';
    const writer = localWriter(chapter.id, edited, restart ? delivery : draft, true);
    provider = writer.server;
    const port = await listen(provider);
    const settings = await api.put('/api/story/model-settings?project_id=' + pid, { data: {
      provider: 'openai', base_url: 'http://127.0.0.1:' + port + '/v1', model: 'stub-writer',
      api_key: 'sk-local-plot-test', timeout_seconds: 20,
    } });
    expect(settings.ok()).toBeTruthy();
    const session = await post('agent/sessions', { title: sessionTitle, chapter_id: chapter.id, authorization_mode: 'full' });
    const artifacts = async () => (await (await api.get('/api/agent/sessions/' + session.id + '/artifacts?project_id=' + pid)).json()).artifacts;
    const read = async () => (await (await api.get('/api/story/chapters/' + chapter.id + '?project_id=' + pid)).json()).content;

    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto(backend.origin);
    await selectTask(page);
    await page.getByRole('textbox', { name: '创作要求' }).fill('按蓝图续写第一章 渡口');
    await page.getByRole('button', { name: '发送', exact: true }).click();

    const work = page.getByTestId('plot-module').getByTestId('plot-workspace');
    const review = page.getByTestId('plot-review-card');
    await expect(work).toBeVisible({ timeout: 45_000 });
    await expectPlotModule(page);
    await expect(work.getByText('1 条建议', { exact: true })).toBeVisible({ timeout: 45_000 });
    await expect(review).toContainText('待你确认', { timeout: 15_000 });
    await work.getByRole('button', { name: '1 条建议', exact: true }).click();
    const notes = work.getByRole('region', { name: '剧情审查' });
    await expect(notes.getByRole('button', { name: /第 1 场.*从跳板上船/ })).toBeVisible();
    await expect(notes.getByText('改从水下潜入渡船。')).toBeVisible();
    await expect(notes.getByRole('button', { name: '采纳建议' })).toHaveCount(0);
    await notes.getByRole('button', { name: '查看改动' }).click();
    await expect(notes.getByRole('button', { name: '采纳建议' })).toBeVisible();
    await notes.getByRole('button', { name: '收起审查' }).click();
    expect(writer.audits).toHaveLength(1);
    const saved = await (await api.get('/api/story/plot-graphs?chapter_id=' + chapter.id + '&project_id=' + pid)).json();
    expect(saved.items).toHaveLength(1);
    const staged = await (await api.get('/api/story/plot-graphs/' + saved.items[0].id + '?project_id=' + pid)).json();
    expect(staged.routes[0].node_ids).toEqual(['n1', 'n2']);
    expect(staged.edges).toMatchObject([{ from: 'n1', to: 'n2', kind: 'cause', reason: '船册只存放在船舱里' }]);
    expect(writer.prompts[0]).toContain(prologue);
    expect(writer.audits[0]).toContain(prologue);
    await expect(work.getByTestId('plot-boundary-previous')).toContainText(prologue);
    await expect(work.getByRole('button', { name: /确认 V3 并起草/ })).toBeEnabled();
    expect(await artifacts()).toEqual([]);
    expect(await read()).toBe(original);

    await expect(page.getByTestId('answer-body').first()).toContainText('剧情图第 3 版已生成', { timeout: 30_000 });
    const planned = writer.prompts.length;
    const input = work.getByLabel('场景标题');
    await page.screenshot({ path: info.outputPath('plot-review-canvas.png') });
    await page.getByRole('button', { name: '关闭剧情图提示' }).click();
    await expect(review).toBeHidden();
    await expect(work.getByRole('button', { name: /确认 V3 并起草/ })).toBeEnabled();
    const views = work.getByRole('group', { name: '剧情图视图' });
    const reading = work.getByTestId('plot-reading');
    const overview = work.getByTestId('plot-overview');
    await expect(reading).toContainText('展示船票');
    await reading.getByRole('button', { name: '第 1 场 · 从跳板上船' }).click();
    await expect(reading).toContainText('船册只存放在船舱里');
    await expect(notes).toBeHidden();
    await views.getByRole('button', { name: '全章' }).click();
    await expect(overview.getByRole('listitem')).toHaveCount(2);
    await overview.getByRole('button', { name: '第 2 场 · 寻找失踪的姐妹' }).click();
    await expect(reading.getByRole('button', { name: '第 2 场 · 寻找失踪的姐妹' })).toHaveAttribute('aria-expanded', 'true');
    await views.getByRole('button', { name: '关系图' }).click();
    await work.getByRole('button', { name: '第 1 场的 1 条建议' }).click();
    await expect(work.getByText('跳板上有守卫，需要交代如何避开盘问。')).toBeVisible();
    await page.screenshot({ path: info.outputPath('plot-review-suggestion.png') });
    await work.getByRole('button', { name: '收起审查' }).click();
    await input.fill(edited);
    await input.blur();
    await views.getByRole('button', { name: '全章' }).click();
    await expect(overview).toContainText(edited);
    await views.getByRole('button', { name: '顺读' }).click();
    await expect(reading).toContainText(edited);
    await expect(work.getByText('审查完成', { exact: true })).toBeVisible({ timeout: 30_000 });
    expect(writer.audits).toHaveLength(2);
    expect(writer.audits[1]).toContain(edited);
    await expect(work.getByRole('button', { name: /确认 V4 并起草/ })).toBeEnabled({ timeout: 10_000 });
    await page.screenshot({ path: info.outputPath('chapter-plot-edit.png') });
    await page.reload();
    await selectTask(page);
    await expect(review).toContainText('V4');
    await review.click();
    await expectPlotModule(page);
    await reading.getByRole('button', { name: '第 1 场 · ' + edited }).click();
    await expect(input).toHaveValue(edited);
    expect(writer.prompts).toHaveLength(planned);
    expect(writer.audits).toHaveLength(2);
    // The author referenced a scene before confirmation. Once drafting starts
    // the plot itself is locked, but the unsent reference stays in the composer.
    if (restart) {
      await work.getByRole('button', { name: '引用到对话' }).click();
      await expect(review).toContainText('1 个节点');
    }
    await work.getByRole('button', { name: /确认 V4 并起草/ }).click();

    const timeline = page.locator('ol[aria-label="任务记录"]');
    const trigger = timeline.getByTestId('draft-review-trigger');
    const dock = page.getByTestId('docked-draft');
    const card = dock.locator('[data-artifact]');
    await expect(trigger).toBeVisible({ timeout: 60_000 });
    await expect(dock).toBeHidden();
    await expect(work).toBeVisible();
    await expect(timeline.getByTestId('artifact-preview')).toHaveCount(0);
    await expect(timeline.getByTestId('artifact-apply')).toHaveCount(0);
    await expect(trigger).not.toContainText(draft);
    expect(writer.prompts.filter(prompt => prompt.includes(edited))).toHaveLength(1);
    expect(writer.prompts.at(-1)).toContain(prologue);
    const stagedDrafts = await artifacts();
    expect(stagedDrafts).toHaveLength(1);
    expect(await read()).toBe(original);
    if (restart) {
      await work.getByRole('button', { name: '查看剧情图 V4 的草稿' }).click();
    } else {
      await trigger.click();
    }
    await expect(card).toHaveAttribute('data-artifact', stagedDrafts[0].artifact_id);
    await expect(card.getByTestId('artifact-diff')).toContainText(draft, { timeout: 15_000 });
    const confirm = card.getByRole('button', { name: restart ? '确认替换整章' : '确认写入正文' });
    await expect(confirm).toBeEnabled({ timeout: 15_000 });
    const expected = restart ? chapterText : original + '\n\n' + draft;
    await card.getByRole('button', { name: '查看正文', exact: true }).click();
    await expect(card.getByTestId('artifact-preview')).toHaveText(expected);
    await expect(card).not.toContainText('交付说明');
    await expect(card).not.toContainText('校验码');
    if (restart) {
      await expect(card).toContainText('原计划续写');
      await card.getByRole('button', { name: '对比原稿' }).click();
      await expect(card.getByTestId('artifact-diff')).toContainText('她等在岸边。');
      await dock.getByRole('button', { name: '收起正文对照' }).click();
      await expect(work).toBeVisible();
      await page.getByRole('button', { name: '查看草稿', exact: true }).click();
      await expect(card).toHaveAttribute('data-artifact', stagedDrafts[0].artifact_id);
      await card.getByRole('button', { name: '修订' }).click();
      await expect(card.getByLabel('成果正文')).toHaveValue(chapterText);
      await expect(card.getByRole('button', { name: '保存修订' })).toBeDisabled();
      await card.getByRole('button', { name: '放弃修改' }).click();
      await expect(review).toContainText('1 个节点');
      await dock.getByRole('button', { name: '收起正文对照' }).click();
      await expect(dock).toBeHidden();
      await page.getByRole('textbox', { name: '创作要求' }).fill('这个版本可以');
      await page.getByRole('button', { name: '发送', exact: true }).click();
      await expect(card).toHaveAttribute('data-artifact', stagedDrafts[0].artifact_id, { timeout: 15_000 });
      await expect(confirm).toBeEnabled();
      expect(writer.prompts).toHaveLength(planned + 1);
    }
    await card.screenshot({ path: info.outputPath('draft-review.png') });
    expect(await read()).toBe(original);
    await confirm.click();
    const receipt = card.getByTestId('artifact-applied-result');
    await expect(receipt).toBeVisible({ timeout: 45_000 });
    await expect(trigger).toContainText('已应用');
    await expect(timeline.getByTestId('artifact-applied-result')).toHaveCount(0);
    await expect(timeline).not.toContainText('修改记录');
    await expect(timeline).not.toContainText('规划下一章');
    await expect(timeline).not.toContainText('章节版本编号');
    await expect(receipt.getByTestId('artifact-applied-diff')).toContainText('写入前后对照');
    await expect(receipt.getByText(/操作编号/)).toBeHidden();
    await page.screenshot({ path: info.outputPath('draft-comparison.png'), animations: 'disabled' });
    await receipt.getByText('修改记录', { exact: true }).click();
    await expect(receipt.getByText(/操作编号/)).toBeVisible();
    await page.screenshot({ path: info.outputPath('draft-applied.png'), animations: 'disabled' });
    expect(await read()).toBe(expected);
    const settlement = await api.get('/api/story/chapters/' + chapter.id + '/settlement?project_id=' + pid);
    expect((await settlement.json()).latest_settlement.status).toBe('pending');
    await expect(card.getByRole('button', { name: '规划下一章' })).toBeVisible();
    if (restart) {
      await card.getByRole('button', { name: '打开正文' }).click();
      await expect(page.getByRole('textbox', { name: '文档正文' }).locator('.cm-line')).toHaveText(expected.split('\n'));
    } else {
      await card.getByRole('button', { name: '本章回顾' }).click();
      await expect(page.getByTestId('chapter-settlement-panel')).toBeVisible();
    }
    expect(await read()).toBe(expected);
  } finally {
    provider?.closeAllConnections();
    provider?.close();
    await backend.stop();
  }
}

test('核对答复直达引用章，上下章共用原答，更新本章回顾后只消除下侧提醒', async ({ page }, info) => {
  test.setTimeout(120_000);
  const backend = await startIsolatedBackend(await freePort());
  let stub: ReturnType<typeof startStubProvider> | undefined;
  try {
    const { api } = backend;
    const pid = (await (await api.get('/api/config')).json()).story.projectId;
    const write = async (path: string, data: object, method = 'POST') => {
      const res = await api.fetch('/api/' + path + '?project_id=' + pid, { method, data });
      expect(res.ok(), await res.text()).toBeTruthy();
      return res.json();
    };
    const chapters = [];
    const entry = '她把旧船票紧紧攥在手心，一路跑向河边。';
    const echo = '船舱里最后一盏油灯还亮着，照着门边的旧木箱。';
    for (const [i, name] of ['第一章 夜航', '第二章 灯火', '第三章 靠岸'].entries()) {
      const path = 'story/chapters';
      const chapter = await write(path, { title: name, content: i === 2 ? echo : '船灯亮了。', note_path: '章节/' + i + '.md', status: 'drafting' });
      chapters.push(chapter);
      if (i === 2) continue;
      await write(path + '/' + chapter.id + '/settlement', {
        actual_exit_state: { location: '渡口' }, deviations: [], new_facts: [], resolved_threads: [],
      }, 'PUT');
      await write(path + '/' + chapter.id, { content: i === 0 ? '岸上的渔人收好最后一张渔网，独自回家了。' : entry + echo,
        expected_revision_id: chapter.current_revision_id,
        expected_updated_at: chapter.updated_at }, 'PATCH');
    }
    const middle = chapters[1];
    const session = await write('agent/sessions', { title: sessionTitle, authorization_mode: 'full' });
    await write('story/plot-graphs', {
      chapter_id: middle.id, session_id: session.id, operation_id: 'compare-plot',
      content: { nodes: [{ id: 'lamp', title: '熄灯', action: entry, outcome: echo }], edges: [], selected_route_id: 'r',
        routes: [{ id: 'r', title: '主线', node_ids: ['lamp'] }] },
    });
    const plan = info.outputPath('read-chapters.json');
    writeFileSync(plan, JSON.stringify([chapters.map(chapter => ({ id: 'read-' + chapter.id,
      function: { name: 'read_chapter', arguments: { chapter_id: chapter.id } } }))]), 'utf8');
    const port = await freePort();
    const url = 'http://127.0.0.1:' + port + '/v1';
    const answer = '## 一、第一章结尾 → 第二章开场\n\n' + '第一章已经熄灯。\n\n'.repeat(20)
      + '## 二、第二章结尾 → 第三章开头\n\n' + '第三章再亮灯需要交代缘由。\n\n'.repeat(16);
    stub = startStubProvider(join(process.cwd(), '..'), port, answer, 0, plan);
    await expect.poll(() => api.get(url + '/models').then(r => r.ok(), () => false), { timeout: 30_000 }).toBe(true);
    await write('story/model-settings', { provider: 'openai', base_url: url, model: 'stub-writer',
      api_key: 'sk-local-plot-test', timeout_seconds: 20 }, 'PUT');
    await write('agent/sessions/' + session.id + '/messages', {
      request_id: 'review', content: '@第二章 灯火 核对第二章的上章结尾和下章开头',
      context: { scope: 'author', mentioned_references: [
        { kind: 'chapter', label: middle.title, source_id: 'chapter:' + middle.id },
      ] },
    });
    await page.setViewportSize({ width: 1350, height: 860 });
    await page.goto(backend.origin);
    await selectTask(page);
    const link = page.getByRole('button', { name: '查看剧情图 · 第二章 灯火' });
    await expect(link).toBeVisible({ timeout: 30_000 });
    const requests: string[] = [];
    page.on('request', req => {
      if (req.method() === 'POST') requests.push(new URL(req.url()).pathname);
    });
    await link.click();
    const work = page.getByTestId('plot-workspace');
    const panel = work.getByRole('region', { name: '跨章承接' });
    await expect(work.getByText('对话已核对', { exact: true })).toHaveCount(2);
    const previous = work.getByTestId('plot-boundary-previous');
    const next = work.getByTestId('plot-boundary-next');
    await expect(previous).toContainText('上章回顾待更新');
    await expect(next).toContainText('本章回顾待更新');
    await page.screenshot({ path: info.outputPath('chat-and-plot.png') });
    await expect(previous.getByRole('button', { name: /自动核对.*未见重句/ })).toBeVisible();
    await next.getByRole('button', { name: /自动核对.*两句相似/ }).click();
    await expect(panel).toContainText('本章剧情图 → 下章正文');
    await expect(panel.getByRole('row').filter({ hasText: '相似句' }).getByRole('cell')).toHaveText([echo, echo]);
    await expect(panel.locator('details dd').first()).toBeHidden();
    await panel.getByText('查看前后文', { exact: true }).click();
    await expect(panel.locator('details dd').first()).toBeVisible();
    await panel.getByRole('button', { name: '收起跨章承接' }).click();
    expect(requests).toEqual([]);
    for (const card of [previous, next]) {
      await card.getByRole('button', { name: '查看核对意见' }).click();
      await expect(panel.getByTestId('answer-body')).toContainText('第三章再亮灯需要交代缘由。');
      await expect(panel.getByRole('heading', { name: card === previous ? /第一章结尾/ : /第二章结尾/ })).toBeInViewport();
      await expect(panel.getByRole('tab', { name: '对话意见' })).toHaveAttribute('aria-selected', 'true');
      await panel.getByRole('button', { name: '收起跨章承接' }).click();
    }
    await next.getByRole('button', { name: '本章回顾待更新' }).click();
    await panel.getByRole('button', { name: '修订回顾' }).click();
    const hook = panel.getByRole('textbox', { name: '实际章末钩子' });
    await hook.fill('灯芯已湿透。');
    await panel.getByRole('tab', { name: '承接对照' }).click();
    await panel.getByRole('tab', { name: '本章回顾' }).click();
    await expect(hook).toHaveValue('灯芯已湿透。');
    await panel.getByRole('button', { name: '保存修订后的回顾' }).click();
    await expect(panel).toContainText('已保存你修订的章末回顾');
    await expect(next).not.toContainText('回顾待更新');
    await expect(next).toContainText('对话已核对');
    await expect(previous).toContainText('上章回顾待更新');
    await expect(panel.evaluate(el => el.scrollWidth <= el.clientWidth)).resolves.toBe(true);
  } finally {
    stub?.kill();
    await backend.stop();
  }
});

test('跨章画布沿用实际结算，支持跳跃、外改过期、重新绑定、重推和相邻章节跳转', async ({ page }, info) => {
  test.setTimeout(150_000);
  const backend = await startIsolatedBackend(await freePort());
  try {
    const { api } = backend;
    const pid = (await (await api.get('/api/config')).json()).story.projectId;
    const write = async (path: string, data: object, method = 'POST') => {
      const response = await api.fetch('/api/' + path + '?project_id=' + pid, { method, data });
      expect(response.status(), await response.text()).toBe(200);
      return response.json();
    };
    const make = (n: number, name: string, content = '') => write('story/chapters', {
      note_path: '章节/' + n + '.md', title: name, content, status: 'drafting',
    });
    const first = await make(1, '第一章 雨夜', '她的船票上多了一行暗号。有人在船舱外敲窗。');
    const second = await make(2, '第二章 暗号');
    await make(3, '第三章 旧码头');
    const session = await write('agent/sessions', { title: sessionTitle, chapter_id: second.id, authorization_mode: 'ask' });
    const create = (chapter: string, nodes: { id: string; title: string; location?: string; action?: string }[]) =>
      write('story/plot-graphs', {
        chapter_id: chapter, session_id: session.id, operation_id: 'g-' + chapter,
        content: { nodes, edges: [], selected_route_id: 'main',
          routes: [{ id: 'main', title: '主线', node_ids: nodes.map(n => n.id) }] },
      });
    await create(first.id, [{ id: 'a', title: '夜渡' }, { id: 'b', title: '船票上的暗号' }]);
    await write('story/chapters/' + first.id + '/settlement', {
      actual_exit_state: { location: '渡船', time_anchor: '深夜', hook: '有人在船舱外敲窗', open_threads: ['暗号指向何处'] },
      deviations: [], resolved_threads: [], new_facts: ['船票背面有暗号'],
    }, 'PUT');
    const scope = 'chapter:' + second.id;
    const current = await (await api.get('/api/story/blueprints/current', { params: { scope_key: scope, project_id: pid } })).json();
    const bp = await write('story/blueprints/drafts', {
      scope_key: scope, content: { kind: 'chapter', title: second.title, purpose: '寻找暗号的主人' },
      base_content_hash: current.content_hash, base_adopted_revision_id: null, base_book_revision_id: null,
      operation_id: 'save-blueprint',
    });
    await write('story/blueprints/adopt', {
      draft_id: bp.draft_id, expected_draft_revision: bp.revision, expected_current_hash: current.content_hash,
      expected_adopted_revision_id: null, operation_id: 'adopt-blueprint',
    });
    const graph = await create(second.id, [
      { id: 'a', title: '藏起船票', location: '码头', action: '避开守夜人' },
      { id: 'b', title: '认出笔迹', action: '发现妹妹曾在这条船上' },
    ]);
    const readGraph = async () => (await api.get('/api/story/plot-graphs/' + graph.id + '?project_id=' + pid)).json();
    await page.setViewportSize({ width: 1440, height: 960 });
    const open = async () => {
      await page.goto(backend.origin);
      await page.getByTestId('app-nav-rail').getByRole('button', { name: '对话', exact: true }).click();
      await selectTask(page);
      const entry = page.getByTestId('app-nav-rail').getByRole('button', { name: '剧情图', exact: true });
      if (await entry.getAttribute('aria-pressed') !== 'true') await entry.click();
      await expect(page.getByTestId('plot-boundary-previous')).toBeVisible({ timeout: 15_000 });
    };
    await open();
    const plot = page.getByTestId('plot-workspace');
    const previous = plot.getByRole('button', { name: '查看上章承接' });
    const panel = plot.getByRole('region', { name: '跨章承接' });
    await expect(plot.getByTestId('plot-boundary-previous')).toContainText('有人在船舱外敲窗');
    await expect(plot.getByTestId('plot-boundary-next')).toContainText('第三章');
    const relations = plot.getByRole('button', { name: '关系图', exact: true });
    await relations.click();
    await expect(plot.locator('.react-flow__node-scene')).toHaveCount(2);
    await expect(plot.locator('.react-flow__edge').filter({ hasText: '剧情过渡待确认' })).toHaveCount(1);
    await page.screenshot({ path: info.outputPath('p8-plot-canvas.png') });
    await previous.click();
    await expect(panel).toContainText('章末回顾');
    await expect(panel).toContainText('暗号指向何处');
    await expect(panel).toContainText('地点发生变化');
    await page.screenshot({ path: info.outputPath('p8-plot-detail.png') });
    await panel.getByRole('button', { name: '标记有意跳跃' }).click();
    await expect.poll(async () => (await readGraph()).nodes[0].intentional_jump).toBe(true);
    await expect(plot.locator('.react-flow__edge').filter({ hasText: '有意跳跃' })).toHaveCount(1);
    expect((await readGraph()).nodes).toHaveLength(2);
    await write('story/chapters/' + first.id, {
      content: '码头只剩一条破船。', expected_revision_id: first.current_revision_id, expected_updated_at: first.updated_at,
    }, 'PATCH');
    await open();
    await relations.click();
    await expect(plot.locator('.react-flow__edge').filter({ hasText: '承接已过期' })).toHaveCount(1);
    await previous.click();
    await expect(panel).toContainText('只剩一条破船');
    await expect(panel).not.toContainText('暗号指向何处');
    await panel.getByRole('button', { name: '重新绑定来源' }).click();
    await expect.poll(async () => (await readGraph()).status).toBe('review');
    await expect(plot.locator('.react-flow__edge').filter({ hasText: '有意跳跃' })).toHaveCount(1);
    if (!(await panel.isVisible())) await previous.click();
    await panel.getByRole('button', { name: '重推首场' }).click();
    await expect(page.getByRole('textbox', { name: '创作要求' })).toHaveValue(/首场|开场/);
    const reference = page.getByLabel('章节剧情', { exact: true });
    await expect(reference.getByTestId('plot-review-card')).toHaveCount(1);
    await expect(reference).toContainText('第二章 暗号');
    await expect(reference).toContainText('1 个节点');
    await expect(page.getByText('移除引用', { exact: true })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('plot-attached-scenes.png') });
    await reference.getByRole('button', { name: '移除剧情引用', exact: true }).click();
    await expect(reference).toContainText('待你确认');
    await expect(page.getByRole('textbox', { name: '创作要求' })).toHaveValue(/首场|开场/);
    await page.getByRole('textbox', { name: '创作要求' }).clear();
    await open();
    await plot.getByRole('button', { name: '展开上章场景' }).click();
    const earlier = plot.getByRole('list', { name: '上章场景' });
    await expect(earlier).toContainText('船票上的暗号');
    await earlier.getByRole('button', { name: /船票上的暗号/ }).click();
    await expect(plot.getByTestId('plot-boundary-next')).toContainText('第二章');
    await plot.getByRole('button', { name: '查看下章承接' }).click();
    await panel.getByRole('button', { name: '打开下章' }).click();
    await plot.getByRole('button', { name: '编排下一章' }).click();
    await expect(page.getByRole('textbox', { name: '创作要求' })).toHaveValue(/第三章 旧码头/);
    await expect(page.getByRole('textbox', { name: '创作要求' })).not.toHaveValue(/重推首场/);
    await expect(reference.getByTestId('plot-review-card').first()).toContainText('第三章 旧码头');
    await expect(reference).toContainText('待编排');
    await expect(page.getByText('已绑定剧情编排章节')).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('plot-attached-chapter.png') });
    expect((await readGraph()).revision).toBe(3);
  } finally {
    await backend.stop();
  }
});
