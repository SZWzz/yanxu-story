import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

/**
 * The theatre is the automatic simulation workspace. Author-driven group
 * chats stay in the existing conversation page and must not leak into the
 * theatre's room selector, creation modes, or composer.
 */
test('推演剧场只展示和创建 simulation 房间，普通群聊留在对话页', async ({ page, request }) => {
  const projectId = `theater-isolation-${Date.now()}`;
  const name = '剧场隔离 · 灯塔计划';
  const created = await request.post('/api/story/projects', {
    data: { project_id: projectId, name, description: 'theater isolation browser gate' },
  });
  expect(created.ok()).toBe(true);

  const cast = [
    { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
    { actor_id: 'lead', role_kind: 'analyst', name: '审校分析' },
  ];
  const simulation = await request.post(`/api/projects/${projectId}/simulations`, {
    data: { title: '剧情推演隔离测试', room_mode: 'simulation', cast },
  });
  expect(simulation.status()).toBe(201);
  const groupChat = await request.post(`/api/projects/${projectId}/simulations`, {
    data: { title: '作者群聊隔离测试', room_mode: 'group_chat', cast },
  });
  expect(groupChat.status()).toBe(201);

  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, name);
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);

  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '推演剧场', exact: true }).click();
  const stage = page.getByRole('region', { name: '推演剧场' });
  await expect(stage).toBeVisible();
  const roomSelect = stage.getByRole('combobox', { name: '选择推演室' });
  await expect(roomSelect.locator('option')).toHaveCount(1);
  await expect(roomSelect.locator('option')).toContainText('剧情推演隔离测试');
  await expect(roomSelect.locator('option')).not.toContainText('作者群聊隔离测试');
  await expect(stage.getByTestId('group-chat-body')).toHaveCount(0);
  await expect(stage.getByRole('button', { name: '群聊设置' })).toHaveCount(0);
  await expect(stage.getByLabel('导演干预指令')).toBeVisible();

  await stage.getByRole('button', { name: '新建推演室', exact: true }).click();
  await expect(stage.getByRole('button', { name: '作者群聊', exact: true })).toHaveCount(0);
  await expect(stage.getByRole('button', { name: '多智能体协作', exact: true })).toHaveCount(0);
  await expect(stage.getByText('群聊模式', { exact: true })).toHaveCount(0);
  await stage.getByLabel('推演标题').fill('新剧情场');
  await stage.getByRole('button', { name: '创建并入场', exact: true }).click();
  await expect(roomSelect.locator('option')).toHaveCount(2);
  await expect(roomSelect.locator('option').filter({ hasText: '新剧情场' })).toHaveCount(1);

  const rooms = (await (await request.get(`/api/projects/${projectId}/simulations`)).json()).rooms as Array<{
    title: string; room_mode: string;
  }>;
  expect(rooms.find(room => room.title === '新剧情场')?.room_mode).toBe('simulation');
  expect(rooms.some(room => room.title === '作者群聊隔离测试' && room.room_mode === 'group_chat')).toBe(true);

  // The ordinary group chat remains available in the existing conversation
  // page's second-column group section, not in the theatre.
  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '对话', exact: true }).click();
  const sidebar = page.getByTestId('conversation-panel');
  const groups = sidebar.getByRole('region', { name: '群聊' });
  await expect(groups.getByRole('button', { name: /作者群聊隔离测试/ })).toBeVisible();
});
