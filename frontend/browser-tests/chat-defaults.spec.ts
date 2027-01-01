import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test('快捷键、侧栏、首页和按蓝图写章节按当前作品的设置新建，换作品不继承', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  const first = 'chat-defaults-' + Date.now();
  const second = first + '-other';
  for (const id of [first, second]) {
    expect((await request.post('/api/story/projects', { data: { project_id: id, name: id } })).ok()).toBe(true);
  }
  const created = await request.post(`/api/projects/${first}/simulations/agents`, { data: {
    name: '潮汐编辑', role_kind: 'critic', persona_prompt: '关注人物的选择。',
    provider_route: 'missing-test-provider', max_requests: 1,
  } });
  expect(created.status()).toBe(201);
  const editor = (await created.json()).agent_id;
  await page.setViewportSize({ width: 1366, height: 820 });
  await page.goto('/');
  const rail = page.getByTestId('app-nav-rail');
  const panel = page.getByTestId('conversation-panel');
  async function switchTo(id: string) {
    await rail.getByRole('button', { name: '切换项目', exact: true }).click();
    const dialog = page.getByTestId('project-switcher');
    await dialog.getByRole('option').filter({ hasText: new RegExp(id + '(?!-other)') }).click();
    await dialog.getByRole('button', { name: '切换项目' }).click();
    await expect(page.getByTestId('workspace-status')).toContainText(id);
  }
  await switchTo(first);
  await rail.getByRole('button', { name: '设置', exact: true }).click();
  const settings = page.getByTestId('settings-page');
  await settings.getByRole('button', { name: '对话与默认智能体' }).click();
  await settings.getByLabel('新建对话默认智能体', { exact: true }).selectOption(editor);
  await settings.getByRole('tab', { name: '请求批准' }).click();
  await settings.getByRole('button', { name: '返回工作区' }).click();
  await expect(panel.getByRole('button', { name: /新建位于 潮汐编辑/ })).toBeVisible();
  for (const method of ['shortcut', 'button', 'home', 'preset', 'other']) {
    if (method === 'other') {
      await switchTo(second);
      await expect(panel.getByRole('button', { name: /新建位于 主执笔/ })).toBeVisible();
    }
    await rail.getByRole('button', { name: '首页' }).click();
    await expect(page.getByRole('heading', { name: /想把故事/ })).toBeVisible();
    const response = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/agent/sessions');
    if (method === 'button') await panel.getByRole('button', { name: '新建对话', exact: true }).click();
    else if (method === 'home') {
      await page.getByLabel('创作要求').fill('只核对时间线。');
      await page.getByRole('button', { name: '发送', exact: true }).click();
    } else if (method === 'preset') await page.getByRole('button', { name: '开始写作任务：按蓝图写章节' }).click();
    else await page.keyboard.press('Control+n');
    const session = await (await response).json();
    expect(session.project_id, method).toBe(method === 'other' ? second : first);
    expect(session.authorization_mode, method).toBe(method === 'other' ? 'auto' : 'ask');
    expect(session.context.custom_agent_id, method).toBe(method === 'other' ? undefined : editor);
    await expect(page.getByTestId(`workspace-tab-${session.id}`).getByRole('tab')).toHaveAttribute('aria-selected', 'true');
  }
});
