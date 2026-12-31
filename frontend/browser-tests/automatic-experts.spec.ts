import { createServer } from 'node:http';
import { expect, test } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';
import { fillSidebarSearch } from './sidebar';

const question = '帮我构思这一章。父亲前面一心要她走，晚饭时却把车票藏了，读起来有点假。';
const task = '核对父亲劝女儿走又藏起车票的动机。';
const finding = '他怕女儿知道自己舍不得，才把车票压在碗底。';
const answer = '可以先写父亲把碗往自己这边挪了挪，再催女儿出门。';
const analysis = 'delegate_readonly_analysis';

// Simulate only the provider. Never issue a tool call unless this model request
// declares the tool. Pause the child response while we inspect the real stream.
function expertProvider() {
  const events: string[] = [];
  const childMethods: string[] = [];
  const materialRefs: string[] = [];
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const server = createServer(async (req, res) => {
    if (req.method === 'GET') {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ object: 'list', data: [{ id: 'stub-expert', object: 'model' }] }));
      return;
    }
    let raw = '';
    req.setEncoding('utf8');
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    const prompt = JSON.stringify(body.messages);
    const tools = (body.tools ?? []).map((tool: { function: { name: string } }) => tool.function.name);
    let call: { name: string; arguments: string } | undefined;
    let content = '先聊聊这顿晚饭。';
    if (prompt.includes(finding)) {
      events.push('汇总');
      content = answer;
    } else if (prompt.includes('只读分析子任务') && prompt.includes(task)) {
      events.push(tools.includes(analysis) ? '子任务还可委派' : '分析');
      const messages: { content?: string }[] = body.messages;
      for (const message of messages) {
        if (typeof message.content !== 'string') continue;
        for (const match of message.content.matchAll(/<expert-skill name="([^"]+)">\s*# ([^\n]+)/g)) {
          childMethods.push(match[1] + ' ' + match[2]);
        }
      }
      await gate;
      content = finding;
    } else if (prompt.includes(question)) {
      if (!events.length && !tools.includes(analysis)
        && tools.includes('request_tool_capabilities') && prompt.includes(analysis)) {
        events.push('发现');
        call = { name: 'request_tool_capabilities', arguments: JSON.stringify({ groups: ['agent.delegation'] }) };
      } else if (!prompt.includes('expert_character')) {
        events.push('缺少人物专家');
      } else if (!events.includes('委派') && tools.includes(analysis)) {
        events.push('委派');
        call = { name: analysis, arguments: JSON.stringify({
          instruction: task, subagent_type: 'expert_character', role: '人物心理专家', budget: 3,
          material_refs: materialRefs, tools: ['read_chapter'],
        }) };
      } else {
        events.push('未能委派');
      }
    }
    const base = { id: 'chatcmpl-expert-' + events.length, model: 'stub-expert', created: Math.floor(Date.now() / 1000) };
    const finish = call ? 'tool_calls' : 'stop';
    const tool = { id: 'expert-' + events.length, type: 'function', function: call };
    if (body.stream) {
      res.setHeader('Content-Type', 'text/event-stream');
      const frame = (delta: object, finish_reason: string | null = null) => res.write('data: ' + JSON.stringify({
        ...base, object: 'chat.completion.chunk', choices: [{ index: 0, delta, finish_reason }],
      }) + '\n\n');
      frame({ role: 'assistant' });
      frame(call ? { tool_calls: [{ ...tool, index: 0 }] } : { content });
      frame({}, finish);
      res.end('data: [DONE]\n\n');
    } else {
      res.setHeader('Content-Type', 'application/json');
      const message = { role: 'assistant', ...(call ? { tool_calls: [tool] } : { content }) };
      res.end(JSON.stringify({ ...base, object: 'chat.completion', choices: [{ index: 0, message, finish_reason: finish }] }));
    }
  });
  return { server, events, release, materialRefs, childMethods };
}

test('只说创作难点就能请人物专家，点击调用行在侧栏读意见，不改正文和会话设置', async ({ page }, info) => {
  test.setTimeout(90_000);
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  const model = expertProvider();
  try {
    const { api } = backend;
    const project_id = (await (await api.get('/api/config')).json()).story.projectId;
    const params = { project_id };
    const modelPort = await listen(model.server);
    const settings = await api.put('/api/story/model-settings', { params, data: {
      provider: 'openai', base_url: 'http://127.0.0.1:' + modelPort + '/v1', model: 'stub-expert',
      api_key: 'sk-local-expert-test', timeout_seconds: 45,
    } });
    expect(settings.ok()).toBe(true);
    const chapter = await (await api.post('/api/story/chapters', { params, data: {
      title: '晚饭', note_path: '晚饭.md', content: '父亲把车票藏在碗底。', status: 'drafting',
    } })).json();
    model.materialRefs.push(chapter.id);
    const title = '父亲为什么要藏起车票';
    const session = await (await api.post('/api/agent/sessions', { params, data: { title, chapter_id: chapter.id } })).json();
    const path = '/api/agent/sessions/' + session.id;
    const get = async (url: string) => {
      const result = await api.get(url, { params });
      expect(result.ok()).toBe(true);
      return result.json();
    };
    const manuscript = async () => {
      const { content, content_hash, current_revision_id, status } = await get('/api/story/chapters/' + chapter.id);
      return { content, content_hash, current_revision_id, status };
    };
    const before = await manuscript();
    const team = await get(path + '/team-collaboration');
    expect(team.enabled).toBe(false);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    await fillSidebarSearch(page, title);
    await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
    await expect(page.getByTestId('stream-status')).toContainText('已连接');
    const composer = page.getByRole('textbox', { name: '创作要求', exact: true });
    await composer.fill(question);
    await expect(page.getByRole('button', { name: /本轮协作|主执笔 · 按需/ })).toHaveCount(0);
    await expect(page.getByTestId('child-runs')).toHaveCount(0);
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect.poll(() => model.events.find(event => !['发现', '委派'].includes(event)), {
      timeout: 30_000,
    }).toBeDefined();
    expect(model.events.at(-1)).toBe('分析');
    expect(model.childMethods).toEqual(['expert-character 人物心理专家']);

    const group = page.getByTestId('child-runs');
    const call = group.getByTestId('child-run');
    const inspector = page.getByTestId('docked-child').getByTestId('child-run-inspector');
    const direct = !model.events.includes('发现');
    await expect(group.getByRole('button')).toHaveCount(1);
    await expect(call).toContainText(/调用.*人物心理专家.*运行中/);
    await expect(group).not.toContainText(task);
    await expect(inspector).toBeHidden();
    if (direct) await expect(page.getByTestId('execution-process-group')).toBeHidden();
    await page.screenshot({ path: info.outputPath('expert-pending-1440.png'), animations: 'disabled' });
    // The document tab strip is lazy. Its loading placeholder must not cover the conversation.
    let releaseDock!: () => void;
    const dockReady = new Promise<void>(resolve => { releaseDock = resolve; });
    await page.route('**/static/assets/DocumentDock-*.js', async route => {
      await dockReady;
      await route.continue();
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(call).toBeVisible();
    try {
      await call.press('Enter');
      await expect(inspector.getByRole('heading', { name: '人物心理专家' })).toBeInViewport();
      await expect(inspector.getByText(task, { exact: true })).toBeInViewport();
    } finally {
      releaseDock();
    }
    await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
    await expect(inspector.getByRole('button', { name: '取消', exact: true })).toBeVisible();
    await expect(composer).toBeHidden();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: info.outputPath('expert-open-390.png'), animations: 'disabled' });
    await page.keyboard.press('Escape');
    await expect(inspector).toBeHidden();
    await expect(composer).toBeVisible();
    model.release();

    await expect(page.getByTestId('answer-body')).toHaveText(answer, { timeout: 30_000 });
    await expect(call).toContainText(/调用.*人物心理专家.*已完成/);
    await expect(group).not.toContainText(finding);
    await expect(group).not.toContainText(task);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    if (direct) await expect(page.getByTestId('execution-process-group')).toBeHidden();
    await expect(page.getByTestId('pov-status')).toHaveText(/作者/);
    await expect(page.getByRole('button', { name: /本轮协作|主执笔 · 按需/ })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('expert-done-390.png'), animations: 'disabled' });
    await call.click();
    await expect(inspector.getByTestId('answer-body')).toHaveText(finding);
    await expect(inspector.getByRole('textbox')).toBeInViewport();
    await page.setViewportSize({ width: 1600, height: 900 });
    await expect(call).toHaveAttribute('aria-current', 'true');
    await expect(composer).toBeInViewport();
    await expect(inspector.getByTestId('answer-body')).toBeInViewport();
    await inspector.getByRole('button', { name: '收起协作助手详情' }).click();
    await expect(call).toBeVisible();
    await expect(page.getByRole('button', { name: /选择模型，当前模型.*stub-expert/ })).toBeVisible();
    await call.press('Enter');
    await expect(inspector.getByRole('heading', { name: '人物心理专家' })).toBeFocused();
    await expect(inspector.getByTestId('answer-body')).toHaveText(finding);
    await page.screenshot({ path: info.outputPath('expert-side-1600.png'), animations: 'disabled' });
    await page.keyboard.press('Escape');
    await expect(call).toBeFocused();
    expect(model.events.join(' ')).toMatch(/^(发现 )?委派 分析 汇总$/);
    const { turns } = await get(path);
    expect(turns).toHaveLength(1);
    expect(turns[0].context.creative_team_result).toBeUndefined();
    expect(turns[0]).toMatchObject({ status: 'succeeded', prompt: question, child_runs: [{
      status: 'succeeded', profile: 'readonly-analysis', expert_kind: 'builtin', subagent_type: 'expert_character',
      role: '人物心理专家', instruction: task, material_refs: [chapter.id], tools: ['read_chapter'],
    }] });
    expect(await get(path + '/team-collaboration')).toMatchObject({
      enabled: team.enabled, source: team.source, counts: { total: 1, succeeded: 1 },
    });
    expect(await manuscript()).toEqual(before);
  } finally {
    model.release();
    if (model.server.listening) await new Promise<void>(resolve => model.server.close(() => resolve()));
    await backend.stop();
  }
});
