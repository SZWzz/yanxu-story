import { createServer } from 'node:http';
import { expect, test } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';
import { listen } from './plotWriter';
import { fillSidebarSearch } from './sidebar';

test('分支推演从已有场景出发，本地模板只预填试写，不发送、不建提案、不改正文', async ({ page }, info) => {
  const socket = createServer();
  const port = await listen(socket);
  await new Promise<void>(resolve => socket.close(() => resolve()));
  const backend = await startIsolatedBackend(port);
  try {
    const { api } = backend;
    const projectId = (await (await api.get('/api/config')).json()).story.projectId;
    const post = async (path: string, data: object) => {
      const response = await api.post('/api/' + path, { params: { project_id: projectId }, data });
      expect(response.status(), await response.text()).toBe(200);
      return response.json();
    };
    const get = async (path: string, params: Record<string, string> = {}) => {
      const response = await api.get('/api/story/' + path, { params: { project_id: projectId, ...params } });
      expect(response.status()).toBe(200);
      return response.json();
    };
    const title = '第一章 晚饭';
    const original = '# 第一章 晚饭\n\n父亲把锅里最后一碗汤盛了出来。\n';
    const thought = '她把包从膝上拿下来，挂到椅背上。';
    const chapter = await post('story/chapters', {
      title, note_path: '章节/晚饭.md', content: original, status: 'drafting',
    });
    const scope = { scope_key: 'chapter:' + chapter.id };
    const current = await get('blueprints/current', scope);
    const draft = await post('story/blueprints/drafts', {
      ...scope,
      content: { kind: 'chapter', title, scene_beats: [{ id: 'bag', title: '饭后', action: thought }] },
      base_content_hash: current.content_hash, base_adopted_revision_id: null, base_book_revision_id: null,
      operation_id: 'save-evening',
    });
    await post('story/blueprints/adopt', {
      draft_id: draft.draft_id, expected_draft_revision: draft.revision, expected_current_hash: current.content_hash,
      expected_adopted_revision_id: null, operation_id: 'adopt-evening',
    });
    const sessionTitle = '晚饭这场戏';
    await post('agent/sessions', { title: sessionTitle, chapter_id: chapter.id });
    const snapshot = async () => {
      const body = await get('chapters/' + chapter.id);
      const plan = await get('blueprints/current', scope);
      return {
        content: body.content, hash: body.content_hash, revision: body.current_revision_id,
        contract: body.contract, status: body.status, plan: plan.content, adopted: plan.adopted_revision_id,
        drafts: (await get('blueprints/drafts', scope)).items,
        graphs: (await get('plot-graphs', { chapter_id: chapter.id })).items,
      };
    };
    const before = await snapshot();
    expect(before.content).toBe(original);
    expect(before.adopted).toBeTruthy();

    // 走真实本地推演接口。若误入模型模式、发送对话或写入正文，拦下请求并让用例失败。
    const branchPath = '/api/story/blueprints/chapters/' + chapter.id + '/branch-sandbox';
    const blocked: string[] = [];
    await page.route('**/*', route => {
      const req = route.request();
      const { origin, pathname } = new URL(req.url());
      if (origin !== backend.origin) return route.abort();
      if (['GET', 'HEAD'].includes(req.method())) return route.continue();
      // 打开项目时的文件扫描与样式预览采用 POST，但都不会覆盖文稿。
      if (req.method() === 'POST' && ['/api/documents/scan', '/api/story/blueprints/style-preview'].includes(pathname)) {
        return route.continue();
      }
      if (pathname === branchPath && req.method() === 'POST' && req.postDataJSON()?.mode === 'template') {
        return route.continue();
      }
      if (/^\/api\/(agent\/sessions\/[^/]+\/messages|story\/(blueprints|narrative-runs|chapters|plot-graphs)|documents)(\/|$)/.test(pathname)) {
        blocked.push(pathname);
        return route.abort();
      }
      return route.continue();
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(backend.origin + '/');
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
    if (await expand.isVisible()) await expand.click();
    await fillSidebarSearch(page, sessionTitle);
    await page.locator('#sidebar-task-list li').filter({ hasText: sessionTitle }).getByTestId('sidebar-task-select').click();
    const composer = page.getByRole('textbox', { name: '创作要求' });
    const previous = '别急着让女儿回家。';
    await composer.fill(previous);
    await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
    const workspace = page.getByTestId('blueprint-workspace');
    await expect(workspace).toBeVisible();
    const directory = workspace.getByRole('button', { name: '章节目录', exact: true });
    if (await directory.isVisible()) await directory.click();
    await workspace.getByRole('button', { name: title, exact: true }).click();
    await workspace.getByRole('button', { name: '帮我构思', exact: true }).click();
    await workspace.getByRole('button', { name: '换个走向', exact: true }).click();
    const panel = workspace.getByTestId('branch-sandbox-panel');
    await expect(panel).toContainText(thought);
    const question = '父亲该不该点破，她只是想再坐一会儿？';
    await panel.getByRole('textbox', { name: '你想试试哪种变化？' }).fill(question);
    await panel.getByRole('combobox', { name: '推演来源' }).selectOption('template');
    const generated = page.waitForResponse(response =>
      new URL(response.url()).pathname === branchPath && response.request().method() === 'POST',
    );
    await panel.getByRole('button', { name: '试试不同写法' }).click();
    const result = await generated;
    expect(result.status()).toBe(200);
    expect(result.request().postDataJSON()).toEqual({ mode: 'template', prompt_hint: question });
    const sandbox = await result.json();
    expect(sandbox).toMatchObject({ generation_source: 'template', fallback_reason: 'author_selected_template' });
    await expect(panel.getByTestId('branch-sandbox-source-badge')).toContainText('本地模板');
    const options = panel.getByRole('article');
    await expect(panel.locator('article:not([role="region"])')).toHaveCount(3);
    const switcher = panel.getByRole('button', { name: '留一点空白' });
    if (await switcher.isVisible()) await switcher.click();
    const option = options.filter({ hasText: '留一点空白' });
    await expect(option.getByRole('button', { name: '存为蓝图提案' })).toBeHidden();
    await page.screenshot({ path: info.outputPath('local-branches.png'), fullPage: true });
    await option.getByRole('button', { name: '试写这一场', exact: true }).click();
    await expect(composer).toHaveValue(/只试写这一场/);
    const prefill = await composer.inputValue();
    expect(prefill.startsWith(previous)).toBe(true);
    expect(prefill).toContain(question);
    expect(prefill).toContain(thought);
    expect(prefill).toContain('留一点空白');
    expect(prefill).toContain('不改正文或蓝图');
    expect(prefill).not.toContain('编排本章剧情图');
    expect((await get('blueprints/chapters/' + chapter.id + '/branch-sandbox/latest')).sandbox)
      .toMatchObject({ sandbox_id: sandbox.sandbox_id, adopted_branch_id: null });
    expect(await snapshot()).toEqual(before);
    expect(blocked).toEqual([]);
  } finally {
    await backend.stop();
  }
});
