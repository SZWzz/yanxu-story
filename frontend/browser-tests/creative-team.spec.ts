import { createServer } from 'node:http';
import { expect, test } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';
import { fillSidebarSearch } from './sidebar';

// Only the model is simulated. Each child answers privately, and the parent
// must have both real replies before it is able to produce the combined answer.
function localTeam() {
  const children: string[] = [];
  const answers: string[] = [];
  const prompts: string[] = [];
  const server = createServer(async (req, res) => {
    if (req.method === 'GET') {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ object: 'list', data: [{ id: 'stub-team', object: 'model' }] }));
      return;
    }
    let raw = '';
    req.setEncoding('utf8');
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    const prompt = JSON.stringify(body.messages);
    prompts.push(prompt);
    let content = '她暂时还不想离开。';
    if (prompt.includes('独立推演一条走向，只返回一个 JSON 对象')) {
      children.push(prompt);
      content = JSON.stringify({
        title: children.length === 1 ? '等一班夜船' : '把船票折起来',
        summary: '父亲听见了第二声汽笛。',
        suggested_direction: '他把门打开，留着一盏灯。',
        suggested_beats: [{ title: '汽笛又响了' }, { title: '父亲开门' }],
      });
    } else if (prompt.includes('等一班夜船') && prompt.includes('把船票折起来')) {
      content = '两种告别，一种在门外，一种在心里。';
    }
    answers.push(content);
    const base = { id: 'chatcmpl-team-' + answers.length, model: 'stub-team', created: Math.floor(Date.now() / 1000) };
    if (body.stream) {
      res.setHeader('Content-Type', 'text/event-stream');
      const frame = (delta: object, finish_reason: string | null = null) => res.write('data: ' + JSON.stringify({
        ...base, object: 'chat.completion.chunk', choices: [{ index: 0, delta, finish_reason }],
      }) + '\n\n');
      frame({ role: 'assistant' });
      frame({ content });
      frame({}, 'stop');
      res.end('data: [DONE]\n\n');
    } else {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ ...base, object: 'chat.completion',
        choices: [{ index: 0, message: { role: 'assistant', content }, finish_reason: 'stop' }],
      }));
    }
  });
  return { server, children, answers, prompts };
}

test('对话里引用带空格的章名只交给主执笔，保留原问题与章节编号', async ({ page }) => {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  const model = localTeam();
  try {
    const { api } = backend;
    const project_id = (await (await api.get('/api/config')).json()).story.projectId;
    const params = { project_id };
    const modelPort = await listen(model.server);
    const settings = await api.put('/api/story/model-settings', { params, data: {
      provider: 'openai', base_url: 'http://127.0.0.1:' + modelPort + '/v1', model: 'stub-team',
      api_key: 'sk-local-team-test', timeout_seconds: 20,
    } });
    expect(settings.ok()).toBeTruthy();
    const title = '第二章 雨中来信';
    const chapter = await (await api.post('/api/story/chapters', { params, data: {
      title, note_path: '章节/第二章.md', content: '信封已经淋湿了。', status: 'drafting',
    } })).json();
    const session = await (await api.post('/api/agent/sessions', { params, data: { title: '核对前后文' } })).json();
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    await fillSidebarSearch(page, '核对前后文');
    await page.locator('#sidebar-task-list li').filter({ hasText: '核对前后文' }).getByTestId('sidebar-task-select').click();
    const composer = page.getByRole('textbox', { name: '创作要求', exact: true });
    await composer.fill('@雨中来信');
    await page.getByRole('option', { name: /^第二章 雨中来信/ }).click();
    const question = '@' + title + ' 核对下第二章的上章结尾和下章开头';
    await composer.fill(question);
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.locator('[data-outcome="succeeded"]')).toBeVisible({ timeout: 30_000 });
    const { turns } = await (await api.get('/api/agent/sessions/' + session.id, { params })).json();
    expect(turns).toHaveLength(1);
    expect(turns[0].context.creative_team).toBeUndefined();
    expect(turns[0].context.mentioned_references).toMatchObject([{ source_id: 'chapter:' + chapter.id, label: title }]);
    expect(turns[0].child_runs ?? []).toEqual([]);
    expect(model.prompts).toHaveLength(1);
    expect(model.prompts[0]).toContain(question);
    expect(model.prompts[0]).toContain('chapter:' + chapter.id);
    const current = await api.get('/api/story/chapters/' + chapter.id, { params });
    expect((await current.json()).content).toBe('信封已经淋湿了。');
  } finally {
    if (model.server.listening) await new Promise<void>(resolve => model.server.close(() => resolve()));
    await backend.stop();
  }
});

test('拒绝邀请保留原稿，单人和指定协作只影响本轮，对比走向返回该轮而非最新一轮', async ({ page }, info) => {
  test.setTimeout(150_000);
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  const model = localTeam();
  try {
    const { api } = backend;
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const post = async (path: string, data: object) => {
      const response = await api.post('/api/' + path, { params: { project_id: project }, data });
      expect(response.ok(), await response.text()).toBe(true);
      return response.json();
    };
    const get = async (path: string, params: Record<string, string> = {}) => {
      const response = await api.get('/api/' + path, { params: { project_id: project, ...params } });
      expect(response.ok(), await response.text()).toBe(true);
      return response.json();
    };
    const title = '第一章 夜船';
    const chapter = await post('story/chapters', {
      title, note_path: '章节/夜船.md', content: '# 第一章 夜船\n\n她听见一声汽笛。', status: 'drafting',
    });
    const scope = { scope_key: 'chapter:' + chapter.id };
    const initial = await get('story/blueprints/current', scope);
    const draft = await post('story/blueprints/drafts', {
      ...scope, content: { kind: 'chapter', title, purpose: '她决定今晚告别。' },
      base_content_hash: initial.content_hash, base_adopted_revision_id: null, base_book_revision_id: null,
      operation_id: 'save-boat',
    });
    await post('story/blueprints/adopt', {
      draft_id: draft.draft_id, expected_draft_revision: draft.revision, expected_current_hash: initial.content_hash,
      expected_adopted_revision_id: null, operation_id: 'adopt-boat',
    });
    const modelPort = await listen(model.server);
    const settings = await api.put('/api/story/model-settings?project_id=' + project, { data: {
      provider: 'openai', base_url: 'http://127.0.0.1:' + modelPort + '/v1', model: 'stub-team',
      api_key: 'sk-local-team-test', timeout_seconds: 20,
    } });
    expect(settings.ok()).toBeTruthy();
    const specialist = await post('projects/' + project + '/simulations/agents', {
      name: '晚风', specialties: ['人物'], auto_participate: false,
    });
    const sessionTitle = '问问告别的写法';
    const session = await post('agent/sessions', { title: sessionTitle, chapter_id: chapter.id });
    const sessionPath = 'agent/sessions/' + session.id;
    const turns = async () => (await get(sessionPath)).turns;
    const rounds = 'story/blueprints/chapters/' + chapter.id + '/branch-sandbox';
    const snapshot = async () => {
      const body = await get('story/chapters/' + chapter.id);
      const plan = await get('story/blueprints/current', scope);
      return {
        content: body.content, hash: body.content_hash, revision: body.current_revision_id,
        contract: body.contract, status: body.status, plan: plan.content, adopted: plan.adopted_revision_id,
        drafts: (await get('story/blueprints/drafts', scope)).items,
        graphs: (await get('story/plot-graphs', { chapter_id: chapter.id })).items,
        artifacts: (await get(sessionPath + '/artifacts')).artifacts,
      };
    };
    const before = await snapshot();
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
    if (await expand.isVisible()) await expand.click();
    await fillSidebarSearch(page, sessionTitle);
    await page.locator('#sidebar-task-list li').filter({ hasText: sessionTitle }).getByTestId('sidebar-task-select').click();

    const composer = page.getByRole('textbox', { name: '创作要求', exact: true });
    const send = page.getByRole('button', { name: '发送', exact: true });
    const workspace = page.getByTestId('blueprint-workspace');
    const panel = workspace.getByTestId('branch-sandbox-panel');
    const invite = async () => {
      if (!await workspace.isVisible()) await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
      await expect(workspace).toBeVisible();
      if (!await panel.isVisible()) {
        const directory = workspace.getByRole('button', { name: '章节目录', exact: true });
        if (await directory.isVisible()) await directory.click();
        await workspace.getByRole('button', { name: title, exact: true }).click();
        await workspace.getByRole('button', { name: '帮我构思', exact: true }).click();
        await workspace.getByRole('button', { name: '换个走向', exact: true }).click();
      }
      await panel.getByRole('textbox', { name: '你想试试哪种变化？' }).fill('她会错过末班船吗？');
      await panel.getByRole('button', { name: '请不同助手分别推演', exact: true }).click();
    };
    const previous = '想听听她的心情。\n以下是我选的素材，保留原意。\n「父亲还在门口。」';
    await composer.fill(previous);
    const header = page.getByTestId('stream-header');
    await expect(header).not.toContainText(chapter.id);
    await header.getByRole('button', { name: '本章蓝图', exact: true }).click();
    await expect(workspace.getByRole('region', { name: '核心走向' })).toBeVisible();
    await expect(workspace.getByRole('heading', { name: title, exact: true })).toBeVisible();
    await expect(workspace.locator(`[data-blueprint-chapter="${chapter.id}"] button[aria-current="page"]`)).toHaveCount(1);
    await invite();
    await page.getByRole('button', { name: '保留原内容', exact: true }).click();
    await expect(composer).toHaveValue(previous);
    const normal = page.getByRole('button', { name: '本轮协作，按需', exact: true });
    await expect(normal).toHaveCount(0);
    await expect(page.getByTestId('pov-status')).toHaveText(/作者/);
    expect(await turns()).toEqual([]);
    expect(model.answers).toEqual([]);
    expect((await get(rounds + '/latest')).sandbox).toBeNull();
    expect(await snapshot()).toEqual(before);

    await expect(page.getByText(/主执笔 · 按需/)).toHaveCount(0);
    const scopeButton = page.getByTestId('pov-status');
    await page.setViewportSize({ width: 390, height: 844 });
    // Narrowing keeps the active blueprint visible. Return to the composer just as a writer would.
    await page.getByRole('navigation', { name: '工作面切换' }).getByRole('tab', { name: '对话', exact: true }).click();
    await expect(composer).toHaveValue(previous);
    await expect(normal).toHaveCount(0);
    await page.screenshot({path: info.outputPath('quiet-composer-390.png')});
    await scopeButton.click();
    await normal.click();
    await expect(page.getByRole('button', {name:'指定协作'})).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({path: info.outputPath('team-options-390.png')});
    await page.getByRole('button', { name: '仅主执笔', exact: true }).click();
    await page.keyboard.press('Escape');
    await expect(scopeButton).toBeFocused();
    await expect(scopeButton).toContainText('仅主执笔');
    await page.setViewportSize({ width: 1600, height: 1000 });
    await send.click();
    await expect.poll(async () => (await turns())[0]?.status, { timeout: 45_000 }).toBe('succeeded');
    const [first] = await turns();
    expect(first.context.creative_team.mode).toBe('solo');
    expect(first.child_runs ?? []).toEqual([]);
    expect(model.children).toEqual([]);
    await expect(normal).toHaveCount(0);
    await expect(page.getByTestId('pov-status')).toHaveText(/作者/);
    await expect(composer).toHaveValue('');

    await invite();
    await expect(composer).toHaveValue(/她会错过末班船吗/);
    await expect(scopeButton).toContainText('独立推演');
    await scopeButton.click();
    await expect(page.getByRole('button', { name: '本轮协作，指定协作', exact: true })).toBeVisible();
    await page.getByRole('checkbox', { name: /晚风.*仅点名时参与/ }).check();
    await expect(page.getByText('2 位助手共最多 6 次模型请求', { exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(scopeButton).toBeFocused();
    expect((await turns()).length).toBe(1);
    expect((await get(rounds + '/latest')).sandbox).toBeNull();
    await send.click();
    await expect.poll(async () => (await turns())[1]?.status, { timeout: 60_000 }).toBe('succeeded');
    const team = (await turns())[1];
    expect(team.context.creative_team).toMatchObject({
      mode: 'selected', independent_branches: true, custom_agent_ids: [specialist.agent_id],
    });
    const result = team.context.creative_team_result;
    expect(result).toMatchObject({ status: 'complete', chapter_id: chapter.id, sandbox_id: expect.any(String) });
    expect(team.child_runs).toHaveLength(2);
    expect(model.children).toHaveLength(2);
    for (const prompt of model.children) {
      expect(prompt).toContain('她会错过末班船吗');
      expect(prompt).not.toMatch(/等一班夜船|把船票折起来/);
    }
    expect(model.answers.filter(answer => answer.startsWith('两种告别'))).toHaveLength(1);
    await expect(normal).toHaveCount(0);
    await expect(page.getByTestId('pov-status')).toHaveText(/作者/);
    const card = page.getByRole('region', { name: '本轮协作结果', exact: true });
    await expect(card.getByTestId('child-run')).toHaveCount(2);
    await expect(card).not.toContainText('作者点名');
    await card.getByRole('button', { name: /调用.*晚风/ }).click();
    const dialogue = page.getByTestId('docked-child').getByTestId('child-run-inspector');
    await expect(dialogue).toContainText('作者点名');
    await expect(dialogue.getByRole('textbox', { name: '追问协作助手' })).toBeVisible();
    await dialogue.getByRole('button', { name: '收起协作助手详情' }).click();
    await page.screenshot({ path: info.outputPath('creative-team-result.png') });

    // A new round is intentionally newer than the one attached to the conversation.
    const newer = await post(rounds, { mode: 'template', prompt_hint: '她不打算走了。' });
    expect(newer.sandbox_id).not.toBe(result.sandbox_id);
    expect((await get(rounds + '/latest')).sandbox.sandbox_id).toBe(newer.sandbox_id);
    const exact = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/' + rounds + '/' + result.sandbox_id);
    await card.getByRole('button', { name: '对比走向', exact: true }).click();
    expect((await exact).ok()).toBe(true);
    await expect(panel).toContainText('等一班夜船');
    await expect(panel).toContainText('把船票折起来');
    await page.screenshot({ path: info.outputPath('creative-team-comparison.png') });
    expect(await snapshot()).toEqual(before);
  } finally {
    if (model.server.listening) await new Promise<void>(resolve => model.server.close(() => resolve()));
    await backend.stop();
  }
});

test('指定两位正文审读专家，同一章汇总并保留原稿，刷新后可单独回看', async ({ page }, info) => {
  test.setTimeout(90_000);
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  const model = localTeam();
  try {
    const { api } = backend;
    const project_id = (await (await api.get('/api/config')).json()).story.projectId;
    const params = { project_id };
    const modelPort = await listen(model.server);
    const settings = await api.put('/api/story/model-settings', { params, data: {
      provider: 'openai', base_url: 'http://127.0.0.1:' + modelPort + '/v1', model: 'stub-team',
      api_key: 'sk-local-team-test', timeout_seconds: 30,
    } });
    expect(settings.ok()).toBeTruthy();
    const chapter = await (await api.post('/api/story/chapters', { params, data: {
      title: '第三章 夜船', note_path: '第三章.md', content: '她听见了一声汽笛。', status: 'drafting',
    } })).json();
    const title = '夜船正文审读';
    const session = await (await api.post('/api/agent/sessions', { params, data: {
      title, chapter_id: chapter.id,
    } })).json();
    expect(session.id).toBeTruthy();
    const open = async () => {
      await page.goto(backend.origin);
      await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
      await fillSidebarSearch(page, title);
      await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
    };
    await open();
    await page.getByRole('textbox', { name: '创作要求', exact: true }).fill('两位各说一处，先不要改稿。');
    await page.getByTestId('pov-status').click();
    await page.getByRole('button', { name: /本轮协作.*按需/ }).click();
    await page.getByRole('button', { name: '指定协作', exact: true }).click();
    for (const role of [/去 AI 味专家/, /文风一致性检查专家/]) {
      await page.getByRole('checkbox', { name: role }).check();
    }
    await expect(page.getByText('2 位助手共最多 6 次模型请求')).toBeVisible();
    await page.screenshot({ path: info.outputPath('prose-reviewers.png') });
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const reports = page.getByRole('region', { name: '本轮协作结果' });
    await expect(reports.getByTestId('child-run')).toHaveCount(2, { timeout: 30_000 });
    const children = model.prompts.filter(p => p.includes('只读分析子任务'));
    expect(children).toHaveLength(2);
    for (const name of ['去 AI 味专家', '文风一致性检查专家']) {
      expect(children.filter(p => p.includes('角色分工：' + name) && p.includes(chapter.id))).toHaveLength(1);
      await expect(reports).toContainText(name);
    }
    await open();
    await expect(reports.getByTestId('child-run')).toHaveCount(2);
    await reports.getByRole('button', { name: /调用.*文风一致性检查专家/ }).click();
    await expect(page.getByTestId('docked-child')).toContainText('她暂时还不想离开。');
    const { turns } = await (await api.get('/api/agent/sessions/' + session.id, { params })).json();
    expect(turns).toHaveLength(1);
    expect(turns[0].child_runs).toHaveLength(2);
    expect(turns[0].context.creative_team_result.status).toBe('complete');
    expect(model.prompts).toHaveLength(3);
    const after = await (await api.get('/api/story/chapters/' + chapter.id, { params })).json();
    expect(after.content).toBe('她听见了一声汽笛。');
  } finally {
    if (model.server.listening) await new Promise<void>(resolve => model.server.close(() => resolve()));
    await backend.stop();
  }
});
