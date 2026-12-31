import { expect, test } from '@playwright/test';
import { createServer } from 'node:http';
import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';
import { fillSidebarSearch } from './sidebar';

test('已起草的剧情图只补审超时角色，刷新恢复审查，仍可查看同一份待审稿', async ({ page }) => {
  test.setTimeout(120_000);
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  // Inside the child runner's finalization window, valid plot JSON must still count.
  const backend = await startIsolatedBackend(port, { STORYIDE_CHILD_DEADLINE_SECONDS: '15' });
  const requests: string[] = [];
  const draft = '她摸到藏在船舷下的旧钥匙。';
  let complete!: () => void;
  const resumed = new Promise<void>(resolve => { complete = resolve; });
  // Stub only the provider. The first logic reviewer hits its real deadline.
  const provider = createServer(async (req, res) => {
    if (req.method === 'GET') return res.end(JSON.stringify({ object: 'list', data: [{ id: 'stub-writer' }] }));
    let raw = '';
    req.setEncoding('utf8');
    for await (const chunk of req) raw += chunk;
    const { messages, stream } = JSON.parse(raw);
    const prompt = JSON.stringify(messages);
    const role = prompt.includes('剧情逻辑审查员') ? 'logic'
      : prompt.includes('人物与世界观审查员') ? 'continuity' : 'author';
    requests.push(role);
    if (role === 'logic') {
      if (requests.filter(r => r === role).length === 1) return;
      await resumed;
    }
    const content = role === 'author' ? (requests.length === 1 ? '渡口是约定地点。' : draft) : '{"issues":[]}';
    const base = { id: 'plot-retry', model: 'stub-writer', created: Math.floor(Date.now() / 1000) };
    const message = { role: 'assistant', content };
    if (stream) {
      res.setHeader('Content-Type', 'text/event-stream');
      const frame = { ...base, object: 'chat.completion.chunk', choices: [{ index: 0, delta: message, finish_reason: 'stop' }] };
      res.end('data: ' + JSON.stringify(frame) + '\n\ndata: [DONE]\n\n');
    } else {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ ...base, object: 'chat.completion', choices: [{ index: 0, message, finish_reason: 'stop' }] }));
    }
  });
  try {
    const { api } = backend;
    const params = { project_id: (await (await api.get('/api/config')).json()).story.projectId };
    const write = async (path: string, data: object, method = 'POST') => {
      const response = await api.fetch('/api/' + path, { method, data, params });
      expect(response.ok(), await response.text()).toBe(true);
      return response.json();
    };
    const read = async (path: string) => (await api.get('/api/' + path, { params })).json();
    await write('story/model-settings', { provider: 'openai', model: 'stub-writer', timeout_seconds: 30,
      base_url: 'http://127.0.0.1:' + await listen(provider) + '/v1', api_key: 'sk-plot-local-test' }, 'PUT');
    const title = '第三章 渡口';
    const original = '她走上跳板。';
    const chapter = await write('story/chapters', { title, content: original, status: 'drafting', note_path: '第三章.md' });
    const scope = 'chapter:' + chapter.id;
    const { content_hash } = await read('story/blueprints/current?scope_key=' + scope);
    const bp = await write('story/blueprints/drafts', { operation_id: 'outline', scope_key: scope,
      content: { kind: 'chapter', title, purpose: '找钥匙' }, base_content_hash: content_hash,
      base_adopted_revision_id: null, base_book_revision_id: null });
    await write('story/blueprints/adopt', { operation_id: 'adopt', draft_id: bp.draft_id,
      expected_draft_revision: bp.revision, expected_current_hash: content_hash, expected_adopted_revision_id: null });
    const session = await write('agent/sessions', { title, chapter_id: chapter.id, authorization_mode: 'auto' });
    const chat = 'agent/sessions/' + session.id;
    await write(chat + '/messages', { request_id: 'context', content: '他们约好了在哪见面？' });
    await expect.poll(async () => (await read(chat)).turns[0]?.status, { timeout: 25_000 }).toBe('succeeded');
    const graph = await write('story/plot-graphs', { operation_id: 'plot', session_id: session.id,
      chapter_id: chapter.id, content: { nodes: [{ id: 'key', title: '找到钥匙', time_anchor: '傍晚' }], edges: [],
        selected_route_id: 'r', routes: [{ id: 'r', title: '主线', node_ids: ['key'] }] } });
    const path = 'story/plot-graphs/' + graph.id;
    await expect.poll(() => read(path + '/audit'), { timeout: 45_000 })
      .toMatchObject({ status: 'timed_out', total: 2, completed: 1 });
    await write(path + '/workflows/' + graph.id + '/confirm', { operation_id: 'draft', mode: 'continue', route_id: 'r',
      session_id: session.id, expected_revision: graph.revision });
    await expect.poll(async () => (await read(path)).status, { timeout: 25_000 }).toBe('draft_ready');
    const { artifact_id } = await read(path);
    const posts: object[] = [];
    page.on('request', req => {
      if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/' + path + '/audit') posts.push(req.postDataJSON());
    });
    await page.setViewportSize({ width: 1600, height: 980 });
    const open = async () => {
      await expect(page.getByTestId('workspace-status')).toBeVisible();
      await fillSidebarSearch(page, title);
      await page.getByTestId('sidebar-task-select').filter({ hasText: title }).click();
      await page.getByTestId('plot-review-card').click();
    };
    await page.goto(backend.origin);
    await open();
    const plot = page.getByTestId('plot-workspace');
    await plot.getByRole('button', { name: '审查超时 1/2' }).click({ timeout: 10_000 });
    const details = plot.getByRole('region', { name: '剧情审查' });
    await expect(details).toContainText('情节');
    await details.getByRole('button', { name: '重试超时审查' }).click();
    await expect(plot).toContainText('审查中 1/2');
    await expect.poll(() => requests.filter(role => role === 'logic')).toHaveLength(2);
    await page.reload();
    await open();
    await expect(plot).toContainText('审查中 1/2');
    complete();
    const completed = plot.getByRole('button', { name: '审查完成' });
    await expect(completed).toBeVisible({ timeout: 15_000 });
    await completed.click();
    await expect(details.getByRole('button', { name: /重试|重新审查|采纳/ })).toHaveCount(0);
    await details.getByRole('button', { name: '收起审查' }).click();
    expect(posts).toEqual([expect.objectContaining({ retry_audit_id: graph.audit_id,
      expected_revision: graph.revision, session_id: session.id })]);
    expect([...requests].sort()).toEqual(['author', 'author', 'continuity', 'logic', 'logic']);
    await plot.getByRole('button', { name: /查看剧情图 V\d+ 的草稿/ }).click();
    const card = page.getByTestId('docked-draft').locator('[data-artifact="' + artifact_id + '"]');
    await expect(card.getByTestId('artifact-diff')).toContainText(draft);
    await card.getByRole('button', { name: '查看正文', exact: true }).click();
    await expect(card.getByTestId('artifact-preview')).toContainText(draft);
    expect((await read('story/chapters/' + chapter.id)).content).toBe(original);
  } finally {
    complete();
    provider.closeAllConnections();
    provider.close();
    await backend.stop();
  }
});
