import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

test('从团队协作打开已完成子代理，在右栏接着问，主对话草稿保持不变', async ({ page }, info) => {
  test.setTimeout(150_000);
  const backend = await startIsolatedBackend(4987);
  let stub: ChildProcess | undefined;
  try {
    const { api } = backend;
    const project = (await (await api.get('/api/config')).json()).story.projectId;
    const post = async (path: string, data: object) => {
      const response = await api.post(`/api/${path}?project_id=${project}`, { data });
      expect(response.ok(), await response.text()).toBe(true);
      return response.json();
    };
    const keeper = await post('story/entities', { kind: 'character', name: '林默', summary: '守塔人' });
    const fact = await post('story/facts', {
      subject_entity_id: keeper.id, predicate: 'keeps', object_value: '灯塔钥匙在门卫室', status: 'active',
    });
    const task = '核对灯塔钥匙的去向';
    const answer = '林默把钥匙放在门卫室。';
    const followUp = '这把钥匙由谁保管？';
    const draft = '接下来检查另一处伏笔';
    const plan = info.outputPath('delegate.json');
    writeFileSync(plan, JSON.stringify([[{
      id: 'check-key',
      function: {
        name: 'delegate_readonly_analysis',
        arguments: { instruction: task, material_refs: [fact.id], tools: ['get_story_fact'], budget: 2 },
      },
    }]]), 'utf-8');
    const provider = 'http://127.0.0.1:4988/v1';
    stub = startStubProvider(join(process.cwd(), '..'), 4988, answer, 0, plan);
    await expect.poll(() => api.get(provider + '/models').then(r => r.ok(), () => false), { timeout: 30_000 }).toBe(true);
    const settings = await api.put(`/api/story/model-settings?project_id=${project}`, { data: {
      provider: 'openai', base_url: provider, model: 'stub-writer', api_key: 'sk-local-child-test', timeout_seconds: 30,
    } });
    expect(settings.ok()).toBe(true);
    const title = '灯塔线索核查';
    const session = await post('agent/sessions', { title });
    const sessionPath = `agent/sessions/${session.id}`;
    const prompt = '请委派子代理核对资料';
    await post(`${sessionPath}/messages`, { request_id: 'ask-about-key', content: prompt });
    const turns = async () => (await (await api.get(`/api/${sessionPath}?project_id=${project}`)).json()).turns;
    await expect.poll(async () => (await turns())[0]?.status, { timeout: 60_000 }).toBe('succeeded');
    const [parent] = await turns();
    const [child] = parent.child_runs;
    expect(child.status).toBe('succeeded');

    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible({ timeout: 30_000 });
    await fillSidebarSearch(page, title);
    await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
    const composer = page.getByRole('textbox', { name: '创作要求', exact: true });
    await composer.fill(draft);
    const dock = page.getByRole('region', { name: '文稿工作区' });
    const tabs = dock.getByRole('tablist', { name: '已打开文档' });
    const start = tabs.getByRole('tab', { name: '开始', exact: true });
    const childTab = tabs.getByRole('tab', { name: /^协作助手/ });
    await page.getByRole('button', { name: '打开文稿', exact: true }).click();
    await expect(start).toHaveAttribute('aria-selected', 'true');
    await page.getByRole('button', { name: /^智能体团队协作/ }).click();
    await page.getByTestId('team-collab-child-list').getByText(task, { exact: true }).click();
    await expect(page.getByTestId('team-collaboration-panel')).toBeHidden();
    await expect(childTab).toHaveAttribute('aria-selected', 'true');
    await expect(start).toHaveAttribute('aria-selected', 'false');
    await expect(page.getByTestId('agent-inspector-rail')).toHaveCount(0);
    const pane = page.getByTestId('docked-child').getByTestId('child-run-inspector');
    await expect(pane).toBeVisible();
    await expect(pane.getByRole('textbox')).toBeEnabled();
    await expect(pane.getByRole('tab')).toHaveCount(0);
    const messageStyle = (element: Element) => {
      const { backgroundColor, borderRadius, padding, fontSize, alignSelf } = getComputedStyle(element);
      return { backgroundColor, borderRadius, padding, fontSize, alignSelf };
    };
    const original = page.getByRole('list', { name: '任务记录', exact: true }).getByText(prompt, { exact: true });
    const bubble = await original.evaluate(messageStyle);
    expect(await pane.getByText(task, { exact: true }).evaluate(messageStyle)).toEqual(bubble);
    const replies = pane.getByTestId('turn-transcript').getByTestId('answer-body');
    await expect(replies).toHaveText([answer]);
    await expect(pane.getByTestId('execution-process-group')).toHaveCount(0);
    const mainBox = (await composer.boundingBox())!;
    expect((await pane.boundingBox())!.x).toBeGreaterThanOrEqual(mainBox.x + mainBox.width);

    const separator = page.getByRole('separator', { name: '调整文稿工作区宽度' });
    const paneWidth = async () => (await pane.boundingBox())!.width;
    const initialWidth = await paneWidth();
    await separator.press('ArrowLeft');
    await expect.poll(paneWidth).toBeGreaterThan(initialWidth);
    const resizedWidth = await paneWidth();
    await pane.getByRole('textbox').fill(followUp);
    await start.click();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(pane).toBeHidden();
    await childTab.click();
    await expect(pane.getByRole('textbox')).toHaveValue(followUp);
    await dock.getByRole('button', { name: '放大', exact: true }).click();
    await expect(composer).toBeHidden();
    await expect.poll(paneWidth).toBeGreaterThan(resizedWidth);
    await dock.getByRole('button', { name: '返回任务', exact: true }).click();
    await expect(composer).toHaveValue(draft);
    await expect.poll(paneWidth).toBeCloseTo(resizedWidth, 0);
    await expect(pane.getByRole('textbox')).toHaveValue(followUp);

    const endpoint = `/api/${sessionPath}/turns/${parent.id}/child-runs/${child.child_run_id}/messages`;
    const [response] = await Promise.all([
      page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === endpoint),
      pane.getByRole('button', { name: /发送/ }).click(),
    ]);
    expect(response.ok(), await response.text()).toBe(true);
    expect(new URL(response.url()).searchParams.get('project_id')).toBe(project);
    expect(response.request().postDataJSON()).toEqual({ message: followUp, request_id: expect.stringMatching(/\S/) });
    expect(await pane.getByText(followUp, { exact: true }).evaluate(messageStyle)).toEqual(bubble);
    // 桩每次都回复同一句。旧答案和本次回答都应可见，且本次请求带上原任务的上下文。
    await expect(replies).toHaveText([answer, answer], { timeout: 30_000 });
    await expect(pane.getByTestId('turn-transcript')).toHaveCount(2);
    await expect(pane.getByTestId('execution-process-group')).toHaveCount(0);
    const { requests } = await (await api.get(provider + '/__test__/requests')).json();
    const messages = JSON.stringify(requests.at(-1).messages);
    expect(messages).toContain('只读分析子任务');
    expect(messages).toContain(answer);
    expect(messages).toContain(followUp);
    await expect(composer).toHaveValue(draft);
    expect(await turns()).toHaveLength(1);
    await page.screenshot({ path: info.outputPath('child-conversation.png') });
    await dock.getByRole('button', { name: '收起文稿工作区' }).click();
    await expect(dock).toBeHidden();
    await expect(composer).toHaveValue(draft);
    await page.setViewportSize({ width: 390, height: 800 });
    await page.getByRole('button', { name: /^智能体团队协作/ }).click();
    await page.getByTestId('team-collab-child-list').getByText(task, { exact: true }).click();
    await expect(pane.getByText(answer, { exact: true })).toHaveCount(2);
    await expect(composer).toBeHidden();
    await expect(pane.getByRole('textbox')).toBeInViewport();
    await expect(pane.getByRole('button', { name: '发送追问' })).toBeInViewport({ ratio: 1 });
    await expect(pane.getByText(followUp, { exact: true })).toBeInViewport({ ratio: 1 });
    const narrow = (await pane.boundingBox())!;
    expect(narrow.x + narrow.width).toBeLessThanOrEqual(390);
    expect((await pane.boundingBox())!.height).toBeGreaterThan(600);
    await page.screenshot({ path: info.outputPath('child-conversation-narrow.png') });
    await page.keyboard.press('Escape');
    await expect(composer).toHaveValue(draft);
  } finally {
    stub?.kill('SIGTERM');
    await backend.stop();
  }
});
