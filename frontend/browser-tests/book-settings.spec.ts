import { writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { join } from 'node:path';
import { expect, test, type Request } from '@playwright/test';
import { startIsolatedBackend, startStubProvider } from './isolatedBackend';
import { listen } from './plotWriter';
import { fillSidebarSearch } from './sidebar';

async function freePort() {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  return port;
}

test('只拟主题，预填不发送，选段外的文字不出编辑器，提案保持待审', async ({ page }, info) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(12_000);
  const backend = await startIsolatedBackend(await freePort());
  let stub: ReturnType<typeof startStubProvider> | undefined;
  try {
    const { api } = backend;
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const path = (resource: string) => '/api/story/' + resource + '?project_id=' + project;
    const book = async () => (await api.get(path('blueprints/current') + '&scope_key=book')).json();
    const drafts = async () => (await (await api.get(path('blueprints/drafts') + '&scope_key=book')).json()).items;
    const original = await book();
    expect(original.book_settings_available).toBe(true);
    const target = original.target_ref;
    const themes = '善意与回报';
    const plan = info.outputPath('local-provider.json');
    writeFileSync(plan, JSON.stringify([
      [{ id: 'read-book', function: { name: 'read_blueprint', arguments: { scope_key: 'book' } } }],
      [{ id: 'stage-settings', function: { name: 'stage_blueprint_proposal', arguments: {
        scope_key: 'book', expected_current_hash: target.current_content_hash,
        expected_adopted_revision_id: target.adopted_revision_id, expected_book_revision_id: target.book_revision_id,
        content: { themes },
      } } }],
    ]), 'utf8');
    const port = await freePort();
    const base = 'http://127.0.0.1:' + port + '/v1';
    const captured = async () => (await (await api.get(base + '/__test__/requests')).json()).requests;
    stub = startStubProvider(join(process.cwd(), '..'), port, '请核对本次设定。', 0, plan);
    await expect.poll(async () => (await api.get(base + '/models').catch(() => null))?.ok()).toBe(true);
    expect((await api.put(path('model-settings'), {
      data: { provider: 'openai', base_url: base, model: 'stub-writer', api_key: 'local-settings-test', timeout_seconds: 25 },
    })).ok()).toBe(true);
    const title = '讨论修钟师';
    const created = await api.post('/api/agent/sessions?project_id=' + project, {
      data: { title, authorization_mode: 'auto' },
    });
    expect(created.ok()).toBe(true);
    const sessionId = (await created.json()).id;
    const posts: Request[] = [];
    page.on('request', request => {
      if (request.method() === 'POST' && /\/(messages|context-preview)$/.test(new URL(request.url()).pathname)) posts.push(request);
    });
    await page.setViewportSize({ width: 1600, height: 980 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await fillSidebarSearch(page, title);
    await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
    const composer = page.getByRole('textbox', { name: '创作要求' });
    await composer.fill('PRIVATE_OLD_DRAFT');
    await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
    const workspace = page.getByTestId('blueprint-workspace');
    await workspace.getByRole('button', { name: '全书设定' }).click();
    const premise = workspace.getByRole('textbox', { name: '创作前提' });
    const quote = '小满不说谢谢，只问吃了没。';
    await premise.fill(quote + 'PRIVATE_LOCAL_SCENE');
    await premise.press('Home');
    for (const _ of quote) await premise.press('Shift+ArrowRight');
    const panel = workspace.getByRole('group', { name: '选择全书设定' });
    await panel.getByRole('checkbox', { name: '主题', exact: true }).check();
    await expect(panel.getByRole('checkbox', { name: '角色声音卡' })).toHaveCount(0);
    const propose = panel.getByRole('button', { name: '只拟这几项' });
    await panel.getByRole('checkbox', { name: /创作前提.*未采用选段/ }).check();
    await panel.getByRole('checkbox', { name: '从空白蓝图另拟' }).check();
    await panel.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath('settings-selection.png'), animations: 'disabled' });
    await propose.click();
    await expect(composer).toHaveValue('PRIVATE_OLD_DRAFT');
    await expect(page.getByRole('button', { name: '追加到末尾' })).toHaveCount(0);
    await page.getByRole('button', { name: '替换输入内容' }).click();
    await expect(composer).toHaveValue(/^请拟定全书蓝图提案，只改我选中的设定.*以下是我选的素材.*小满不说谢谢/s);
    const prompt = await composer.inputValue();
    expect(prompt).not.toMatch(/PRIVATE_|stage_blueprint|read_blueprint/);
    const scope = page.getByRole('status', { name: '本次全书设定' });
    await expect(scope).toContainText('主题');
    expect(posts).toHaveLength(0);
    expect(await captured()).toHaveLength(0);
    expect(await drafts()).toEqual([]);
    await page.screenshot({ path: info.outputPath('settings-before-send.png') });

    const response = page.waitForResponse(res => res.request().method() === 'POST' &&
      new URL(res.url()).pathname === '/api/agent/sessions/' + sessionId + '/messages');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const accepted = await response;
    expect(accepted.ok(), await accepted.text()).toBe(true);
    expect(posts.map(req => new URL(req.url()).pathname.split('/').pop())).toEqual(['context-preview', 'messages']);
    for (const post of posts) {
      const payload = post.postDataJSON();
      expect(payload.context).toMatchObject({ query: prompt, work_scope: 'project', write_policy: 'candidate_only' });
      expect(payload.context.book_selection).toEqual({
        sections: ['themes'], character_ids: [], base_revision_id: original.adopted_revision_id,
      });
      expect(JSON.stringify(payload)).not.toMatch(/PRIVATE_|_book_settings|_blueprint_request/);
    }
    await expect(scope).toHaveCount(0);
    await expect(page.getByTestId('answer-body').getByText('请核对本次设定。')).toBeVisible({ timeout: 30_000 });
    expect(JSON.stringify(await captured())).not.toContain('PRIVATE_');
    const proposals = await drafts();
    expect(proposals).toHaveLength(1);
    expect(proposals[0]).toMatchObject({ status: 'proposed', origin: 'ai', scope_key: 'book' });
    const staged = await (await api.get(path('blueprints/drafts/' + proposals[0].id))).json();
    expect(staged.content).toEqual({ ...original.content, themes });
    expect(staged.source.book_settings).toMatchObject({
      mode: 'selected', sections: ['themes'], character_ids: [],
    });
    expect(staged.dependency).not.toHaveProperty('book_settings');
    expect(await book()).toMatchObject({ adopted_revision_id: original.adopted_revision_id, content_hash: original.content_hash });
    expect((await (await api.get(path('chapters'))).json()).chapters).toEqual([]);
  } finally {
    stub?.kill();
    await backend.stop();
  }
});


test('从声音总览打开人物，拟定声音卡，待作者采用后只修改这个人物', async ({ page }, info) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(12_000);
  const backend = await startIsolatedBackend(await freePort());
  let stub: ReturnType<typeof startStubProvider> | undefined;
  try {
    const { api } = backend;
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const path = (resource: string) => '/api/story/' + resource + '?project_id=' + project;
    const book = async () => (await api.get(path('blueprints/current') + '&scope_key=book')).json();
    const initial = await book();
    const created = await api.post(path('entities'), { data: { kind: 'character', name: '小满' } });
    expect(created.ok(), await created.text()).toBe(true);
    const actor = await created.json();
    const url = path('entities/' + actor.id + '/profile');
    const saved = await api.patch(url, { data: {
      expected_revision_id: actor.revision_id, profile: { personality: '好客', speech_traits: '用问候代替道谢' },
    } });
    expect(saved.ok(), await saved.text()).toBe(true);
    const original = await saved.json();
    const plan = info.outputPath('voice-provider.json');
    writeFileSync(plan, JSON.stringify([
      [{ id: 'schema', function: { name: 'get_material_schema', arguments: { entity_id: actor.id } } }],
      [{ id: 'read', function: { name: 'get_material_detail', arguments: { entity_id: actor.id } } }],
      [{ id: 'stage', function: { name: 'stage_material_change', arguments: {
        entity_id: actor.id, source_revision: original.revision_id, reason: '用问候代替道谢',
        changes: { profile: { 'builtin:catchphrases': ['吃了没？'], 'builtin:dialogue_example': '给你留了饭。' } },
      } } }],
    ]), 'utf8');
    const port = await freePort();
    const base = 'http://127.0.0.1:' + port + '/v1';
    stub = startStubProvider(join(process.cwd(), '..'), port, '请到人物资料核对声音卡。', 0, plan);
    await expect.poll(async () => (await api.get(base + '/models').catch(() => null))?.ok()).toBe(true);
    expect((await api.put(path('model-settings'), {
      data: { provider: 'openai', base_url: base, model: 'stub-writer', api_key: 'local-voice-test', timeout_seconds: 25 },
    })).ok()).toBe(true);
    const posts: Request[] = [];
    page.on('request', request => {
      if (request.method() === 'POST' && /\/(messages|context-preview)$/.test(new URL(request.url()).pathname)) posts.push(request);
    });
    await page.setViewportSize({ width: 1600, height: 980 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    async function openCharacter() {
      await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
      const workspace = page.getByTestId('blueprint-workspace');
      await workspace.getByRole('button', { name: '全书设定' }).click();
      await workspace.getByText(/角色声音总览/).first().click();
      await expect(workspace.getByText(/用问候代替道谢/).first()).toBeVisible();
      await workspace.getByRole('button', { name: /查看小满的人物资料/ }).click();
      await expect(page.getByTestId('story-entity-detail')).toBeVisible();
    }
    await openCharacter();
    await page.getByRole('button', { name: '为该角色拟声音卡' }).click();
    const composer = page.getByRole('textbox', { name: '创作要求' });
    await expect(composer).toHaveValue(/小满/);
    expect(await composer.inputValue()).not.toContain(actor.id);
    await expect(page.getByRole('status', { name: '本次角色声音' })).toContainText('小满');
    expect(posts).toHaveLength(0);
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.getByTestId('answer-body').getByText('请到人物资料核对声音卡。')).toBeVisible({ timeout: 30_000 });
    expect(posts.some(req => new URL(req.url()).pathname.endsWith('/messages'))).toBe(true);
    for (const post of posts) {
      expect(post.postDataJSON().context).toMatchObject({ voice_target: actor.id, write_policy: 'candidate_only' });
      expect(post.postDataJSON().context).not.toHaveProperty('book_selection');
    }
    expect((await (await api.get(url)).json()).profile).toEqual(original.profile);
    const pending = await (await api.get(path('proposals') + '&status=pending')).json();
    expect(pending.proposals).toHaveLength(1);
    expect(pending.proposals[0].kind).toBe('material_update');
    // An already-open character should refresh without a page reload.
    if (!(await page.getByTestId('story-entity-detail').isVisible())) await openCharacter();
    const section = page.getByTestId('material-candidates');
    await expect(section.getByText(/吃了没？/)).toBeVisible();
    await section.getByRole('button', { name: '采用所选' }).click();
    await expect.poll(async () => (await (await api.get(url)).json()).profile).toEqual({
      ...original.profile, catchphrases: ['吃了没？'], dialogue_example: '给你留了饭。',
    });
    const dossier = page.locator('section[aria-labelledby="character-profile-title"]');
    await expect(dossier.getByText(/吃了没？/)).toBeVisible();
    await dossier.getByRole('button', { name: '编辑', exact: true }).click();
    await dossier.getByRole('textbox', { name: /口头禅/ }).fill('吃过没？\n坐下聊。');
    await dossier.getByRole('textbox', { name: /禁用表达/ }).fill('谢谢');
    await dossier.getByRole('button', { name: '保存人物设定' }).click();
    await expect.poll(async () => (await (await api.get(url)).json()).profile).toEqual({
      ...original.profile, catchphrases: ['吃过没？', '坐下聊。'], taboo_phrases: ['谢谢'], dialogue_example: '给你留了饭。',
    });
    expect(await book()).toEqual(initial);
  } finally {
    stub?.kill();
    await backend.stop();
  }
});
