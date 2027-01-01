import { spawnSync } from 'node:child_process';
import { join, basename } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { backendPython } from './pythonCommand';
import { selectAndSwitchProject } from './project-switcher';

// Local scripted provider only. The answer text contains no action or markup.
let backend: IsolatedBackend;
const project = 'creation-guide';
let session = '';
test.use({ actionTimeout: 12000 });
async function selectSession(page: Page) {
  const navRail = page.getByTestId('app-nav-rail');
  const sidebar = page.locator('aside[aria-label="项目与创作任务"]');
  if (!await sidebar.isVisible().catch(() => false)) {
    const chatTab = navRail.getByRole('button', { name: '对话', exact: true });
    if (await chatTab.isVisible().catch(() => false)) await chatTab.click();
  }
  const rail = page.getByRole('button', { name: '展开任务侧栏', exact: true });
  if (await rail.first().isVisible().catch(() => false)) await rail.first().click();
  const expand = page.getByRole('button', { name: '展开对话列表' });
  if (await expand.isVisible().catch(() => false)) await expand.click();
  // 侧栏的搜索框要**限定在侧栏里**：蓝图工作区也有一个「搜索章节」的 searchbox，
  // 不限定范围时 `getByRole('searchbox')` 命中两个，strict 模式直接抛错。
  const search = sidebar.getByRole('searchbox');
  if (!await search.isVisible().catch(() => false)) {
    await sidebar.getByRole('button', { name: '搜索对话', exact: true }).click();
  }
  await search.fill('起步验证');
  await page.locator('#sidebar-task-list li').filter({ hasText: '起步验证' }).getByTestId('sidebar-task-select').click();
}
async function openGuide(page: Page) {
  const details = page.getByTestId('creation-guide-details');
  await expect(details).toBeVisible();
  if (await details.getAttribute('open') === null) await page.getByTestId('creation-guide-toggle').click();
}
async function openProject(page: Page, name = '雾城来信') {
  await page.goto(backend.origin);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, name);
}
function stageBook() {
  expect(basename(backend.vault)).toMatch(/^storyide-isolated-/);
  const repo = join(process.cwd(), '..');
  const script = [
    'import json, sys', 'from backend.story_state import StoryStateStore',
    'store=StoryStateStore(sys.argv[1], project_id=sys.argv[2])', 'service=store.blueprint_service()',
    'current=service.current("book")',
    'content=current["content"] | {"premise":"修补师能听见旧物的最后一句话。", "synopsis":"她从一封旧信中发现雾城失忆的秘密。"}',
    'result=service.stage_proposal(target_snapshot=current["target_ref"], content=content, source={"kind":"agent_tool_call", "session_id":sys.argv[3]}, operation_id="browser-guide-book")',
    'print(json.dumps(result["proposal"]))',
  ].join('\n');
  const result = spawnSync(backendPython(repo), ['-c', script, backend.vault, project, session], { cwd: repo, encoding: 'utf-8' });
  expect(result.status, result.stderr).toBe(0);
  return JSON.parse(result.stdout) as { id: string };
}
test.beforeAll(async () => {
  backend = await startIsolatedBackend(4267);
  expect((await backend.api.post('/api/story/projects', { data: { project_id: project, name: '雾城来信' } })).ok()).toBe(true);
  session = (await (await backend.api.post('/api/agent/sessions?project_id=' + project, { data: { title: '起步验证' } })).json()).id;
});
test.afterAll(async () => { await backend?.stop(); });

test('起步预填→真实草案审阅与采用→资料→首章交接；没有自动模型调用', async ({ page }, info) => {
  test.setTimeout(120000);
  let modelPosts = 0;
  page.on('request', request => { if (request.method() === 'POST' && /\/messages(?:\?|$)|\/ai\/test/.test(request.url())) modelPosts++; });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openProject(page);
  await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
  await expect(page.getByRole('region', { name: '新作品起步', exact: true })).toHaveCount(0);
  await selectSession(page);
  const guide = page.getByRole('region', { name: '新作品起步', exact: true });
  const input = page.getByRole('textbox', { name: '创作要求' });
  await expect(guide).toHaveCount(0);
  await input.fill('旧物会说话，这句先保留 /新作品');
  await page.getByRole('option', { name: /新作品起步/ }).click();
  await expect(input).toHaveValue(/旧物会说话，这句先保留/);
  await page.getByRole('button', { name: '替换输入内容' }).click();
  await expect(input).toHaveValue(/先了解关键方向/);
  expect(modelPosts).toBe(0);
  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    const ready = page.waitForResponse(response => response.url().includes('/projects/' + project + '/creation-guide?') && response.url().includes(session));
    await page.reload();
    await ready;
    await expect(page.getByRole('tab', { name: '起步验证', selected: true })).toBeVisible();
    await expect(guide).toHaveCount(0);
    await expect(page.getByText('有一个故事想法？可以先梳理蓝图，再整理人物与设定。')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath('creation-guide-' + theme + '-' + width + '.png'), animations: 'disabled' });
  }
  const stubPort = 4268;
  const base = `http://127.0.0.1:${stubPort}/v1`;
  const stub = startStubProvider(join(process.cwd(), '..'), stubPort, '先聊聊雾城里的旧信。', 0);
  try {
    await expect.poll(async () => {
      try { return (await backend.api.get(base + '/models')).ok(); } catch { return false; }
    }, { timeout: 20_000 }).toBe(true);
    const configured = await backend.api.put('/api/story/model-settings?project_id=' + project, {
      data: { provider: 'openai', base_url: base, model: 'stub-writer', api_key: 'local-guide-test', timeout_seconds: 30 },
    });
    expect(configured.ok()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.reload();
    await input.fill('请结合本书书名《雾城来信》，开始创作吧');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.getByTestId('answer-body').getByText('先聊聊雾城里的旧信。')).toBeVisible({ timeout: 30_000 });
    const offer = page.getByRole('button', { name: '开始梳理全书蓝图' });
    await expect(offer).toBeVisible();
    await expect(guide).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('creation-guide-reply.png'), animations: 'disabled' });
    const guideUrl = '/api/story/projects/' + project + '/creation-guide?session_id=' + session;
    const state = await (await backend.api.get(guideUrl)).json();
    expect(state.control.version).toBe(0);
    expect(state.suggestion.turn_id).toBeTruthy();
    await input.fill('这个文风还可以');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.getByTestId('answer-body').getByText('先聊聊雾城里的旧信。')).toHaveCount(2, { timeout: 30_000 });
    await expect(offer).toBeVisible();
    await expect(page.getByRole('button', { name: '暂不引导' })).toBeVisible();
    await expect(guide).toHaveCount(0);
    const latest = await (await backend.api.get(guideUrl)).json();
    expect(latest.control.version).toBe(0);
    expect(latest.suggestion.turn_id).toBeTruthy();
    expect(latest.suggestion.turn_id).not.toBe(state.suggestion.turn_id);
    await page.reload();
    const acceptance = page.waitForRequest(request => request.method() === 'POST'
      && request.url().includes('/projects/' + project + '/creation-guide/actions'));
    await offer.click();
    expect((await acceptance).postDataJSON()).toMatchObject({
      session_id: session, action: 'start', expected_version: 0, suggestion_turn_id: latest.suggestion.turn_id,
      instance: latest.instance, expected_fingerprint: latest.fingerprint,
    });
    await expect(guide).toBeVisible();
    await expect(input).toHaveValue(/只讨论/);
    expect(modelPosts).toBe(2);
    await page.screenshot({ path: info.outputPath('creation-guide-accepted.png'), animations: 'disabled' });
    await input.fill('');
  } finally {
    stub.kill();
  }
  stageBook();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.reload();
  await expect(guide.getByTestId('creation-guide-details')).not.toHaveAttribute('open', '');
  await expect(guide.getByRole('button', { name: '查看蓝图草案' })).not.toBeVisible();
  await page.screenshot({ path: info.outputPath('creation-guide-active-collapsed-dark-1440.png'), animations: 'disabled' });
  await openGuide(page);
  // 起步时直接回到对应蓝图，只审阅本轮提案。
  await guide.getByRole('button', { name: '查看蓝图草案' }).click();
  const inbox = page.getByTestId('blueprint-workspace');
  const review = inbox.getByTestId('blueprint-suggestion-review');
  await expect(review).toContainText('修补师能听见旧物的最后一句话。');
  await expect(page.getByTestId('version-workspace')).toHaveCount(0);
  await review.getByRole('button', { name: '先放下' }).click();
  await expect(review).not.toBeVisible();
  await inbox.getByRole('button', { name: '助手建议' }).click();
  await expect(review).toBeVisible();
  const currentUrl = '/api/story/blueprints/current?project_id=' + project + '&scope_key=book';
  expect((await (await backend.api.get(currentUrl)).json()).adopted_revision_id).toBeNull();
  await page.screenshot({ path: info.outputPath('creation-guide-book-review-dark-1440.png'), animations: 'disabled' });
  await review.getByRole('button', { name: '采用这版' }).click();
  await expect(inbox).toContainText('已采用这版蓝图');
  await expect(review).toHaveCount(0);
  expect((await (await backend.api.get(currentUrl)).json()).adopted_revision_id).toBeTruthy();
  await selectSession(page);
  await openGuide(page);
  await guide.getByRole('button', { name: '整理资料清单' }).click();
  const replace = page.getByRole('button', { name: '替换输入内容' });
  if (await replace.isVisible().catch(() => false)) await replace.click();
  await expect(input).toHaveValue(/先别保存/);
  const materialsBefore = await (await backend.api.get('/api/story/entities?project_id=' + project)).json();
  expect(materialsBefore.entities ?? materialsBefore.items ?? materialsBefore).toEqual([]);
  await openGuide(page);
  await guide.getByRole('button', { name: '暂不建档，先规划首章' }).click();
  await expect(guide).toContainText('规划首章蓝图');
  // The chapter is created by this explicit test action, not by opening guidance.
  const createdChapter = await backend.api.post('/api/story/chapters?project_id=' + project, {
    data: { title: '第一章 旧信', note_path: 'chapters/one.md', status: 'planned' },
  });
  expect(createdChapter.ok()).toBe(true);
  const chapterId = (await createdChapter.json()).id as string;
  await input.fill('/目标');
  await page.getByRole('option', { name: /第 1 章 · 第一章 旧信/ }).click();
  await openGuide(page);
  await guide.getByRole('button', { name: '选用当前目标章' }).click();
  await openGuide(page);
  await guide.getByRole('button', { name: '查看本章蓝图' }).click();
  await page.getByText('展开章纲', { exact: true }).click();
  await page.getByRole('textbox', { name: '本章目的', exact: true }).fill('让修补师发现旧信里藏着另一个人的记忆。');
  await page.getByRole('button', { name: '保存草稿', exact: true }).click();
  await expect(inbox.getByText('草稿已保存', {exact:true})).toBeVisible();
  await inbox.getByRole('button', {name:'核对并采用'}).click();
  await inbox.getByRole('button', {name:'采用这版', exact:true}).click();
  await expect(page.getByRole('region', { name: '蓝图编辑' })).toContainText('已采用');
  await selectSession(page);
  await expect(guide).toContainText('编排本章剧情图');
  await expect(guide).toContainText('第一章 旧信');
  await expect(guide.getByRole('button', { name: '起草正文草稿' })).toHaveCount(0);
  const chapterUrl = '/api/story/chapters/' + chapterId + '?project_id=' + project;
  const beforeDraft = await (await backend.api.get(chapterUrl)).json();
  await input.fill('这句创作要求要保留');
  await openGuide(page);
  await guide.getByRole('button', { name: '编排本章剧情图' }).click();
  await expect(input).toHaveValue('这句创作要求要保留');
  await page.getByRole('button', { name: '保留原内容', exact: true }).click();
  await openGuide(page);
  await guide.getByRole('button', { name: '编排本章剧情图' }).click();
  await page.getByRole('button', { name: '替换输入内容', exact: true }).click();
  await expect(input).toHaveValue(/按目标章节蓝图起草正文/);
  await expect(input).toHaveValue(/等我确认剧情图后再动笔/);
  await expect(page.getByTestId('workflow-hint')).toContainText('蓝图');
  expect(await (await backend.api.get(chapterUrl)).json()).toEqual(beforeDraft);
  // Return to ordinary chat via the existing slash control, then pause.
  await input.fill('/普通回答');
  await page.getByRole('option', { name: /普通回答/ }).click();
  await openGuide(page);
  await guide.getByRole('button', { name: '暂停起步引导' }).click();
  await expect(guide).toHaveCount(0);
  await page.reload();
  await expect(guide).toHaveCount(0);
  const paused = await (await backend.api.get('/api/story/projects/' + project + '/creation-guide?session_id=' + session)).json();
  expect(paused.control.status).toBe('paused');
  expect(modelPosts).toBe(2);
  expect(await (await backend.api.get('/api/story/entities?project_id=' + project)).json()).toEqual(materialsBefore);
});

test('已有正文只预填本章审校，保留作者控制权和当前正文', async ({ page }) => {
  const pid = 'creation-review';
  const title = '第三章 暴雨';
  const content = '雨一直下到天明。';
  const post = async (path: string, data: object) => {
    const response = await backend.api.post(path, { data });
    expect(response.ok()).toBe(true);
    return response.json();
  };
  await post('/api/story/projects', { project_id: pid, name: '已有正文审校' });
  const chapter = await post('/api/story/chapters?project_id=' + pid, {
    title, content, note_path: 'chapters/rain.md', status: 'drafting',
  });
  const task = await post('/api/agent/sessions?project_id=' + pid, { title: '起步验证', chapter_id: chapter.id });
  await post('/api/story/projects/' + pid + '/creation-guide/actions', {
    session_id: task.id, action: 'start', expected_version: 0, operation_id: 'review-start',
  });
  let sent = 0;
  page.on('request', req => { if (req.method() === 'POST' && /\/messages(?:\?|$)/.test(req.url())) sent++; });
  await openProject(page, '已有正文审校');
  await selectSession(page);
  await openGuide(page);
  await expect(page.getByTestId('creation-guide-toggle')).toContainText(title);
  await page.getByRole('button', { name: '只读检查一致性' }).click();
  await expect(page.getByRole('textbox', { name: '创作要求' })).toHaveValue(/只读检查.*一致性/);
  await expect(page.getByRole('status', { name: '成果目标' })).toContainText(title);
  await expect(page.getByTestId('authorization-mode-trigger')).toContainText('本次只读');
  await expect(page.getByTestId('workflow-hint')).toContainText('问题');
  expect(sent).toBe(0);
  expect((await (await backend.api.get('/api/story/chapters/' + chapter.id + '?project_id=' + pid)).json()).content).toBe(content);
});

test('低高度和触屏保留输入与动作，键盘和IME不会自动发送', async ({ browser }, info) => {
  test.setTimeout(90000);
  const touchProject = 'creation-touch';
  expect((await backend.api.post('/api/story/projects', { data: { project_id: touchProject, name: '触屏新作品' } })).ok()).toBe(true);
  const touchSession = (await (await backend.api.post('/api/agent/sessions?project_id=' + touchProject, { data: { title: '起步验证' } })).json()).id;
  await backend.api.post('/api/story/projects/' + touchProject + '/creation-guide/actions', { data: { session_id: touchSession, action: 'start', expected_version: 0, operation_id: 'touch-start' } });
  const context = await browser.newContext({ hasTouch: true, viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
  const page = await context.newPage();
  let sent = 0;
  page.on('request', r => { if (r.method() === 'POST' && /\/messages(?:\?|$)/.test(r.url())) sent++; });
  try {
    await openProject(page, '触屏新作品');
    await selectSession(page);
    const guide = page.getByRole('region', { name: '新作品起步', exact: true });
    const input = page.getByRole('textbox', { name: '创作要求' });
    await expect(guide).toBeVisible();
    expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);
    for (const height of [480, 360]) {
      await page.setViewportSize({ width: 749, height });
      await expect(input).toBeInViewport();
      const start = guide.getByTestId('creation-guide-toggle');
      await start.scrollIntoViewIfNeeded();
      await expect(start).toBeInViewport();
      const bounds = await start.boundingBox();
      expect(bounds!.height).toBeGreaterThanOrEqual(44);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath('creation-guide-touch-749x' + height + '.png'), animations: 'disabled' });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await guide.getByTestId('creation-guide-toggle').focus();
    await page.keyboard.press('Enter');
    await guide.getByRole('button', { name: '梳理蓝图', exact: true }).click();
    await expect(input).toHaveValue(/全书蓝图/);
    await input.dispatchEvent('compositionstart', { data: '' });
    await input.dispatchEvent('compositionupdate', { data: '雾城' });
    await input.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true, keyCode: 229 });
    await input.dispatchEvent('compositionend', { data: '雾城' });
    expect(sent).toBe(0);
  } finally { await context.close(); }
});
