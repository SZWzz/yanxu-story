import { expect, test } from '@playwright/test';

/**
 * Browser gate for the Hermes Desktop-style author group chat.
 *
 * A room must be an ordinary conversation in the EXISTING 对话 workspace:
 * same navigation, tab strip, reading column and PromptBar composer. The real
 * bundled app and simulation REST backend run in Playwright's throwaway vault.
 * The two custom agents deliberately use an unavailable provider route. The
 * server executes the message path and persists the author row, but reaches no
 * model or credential. The test asserts the honest failure and author-message
 * preservation instead of fabricating a reply.
 */
test('群聊复用现有对话页面：侧栏入口、标签、现有输入框、@点名、失败如实提示、改名与解散', async ({ page, request }) => {
  const projectId = `group-chat-${Date.now()}`;
  const name = '群聊门禁 · 灯塔计划';
  const created = await request.post('/api/story/projects', {
    data: { project_id: projectId, name, description: 'Hermes Desktop-style author group chat browser gate' },
  });
  expect(created.ok()).toBe(true);

  // The ordinary 对话 page needs at least one normal Agent session to sit
  // beside the room in the SAME tab strip. Create it through the real API.
  const ordinarySession = await request.post(`/api/agent/sessions?project_id=${encodeURIComponent(projectId)}`, {
    data: { title: '普通章节对话' },
  });
  expect(ordinarySession.ok()).toBe(true);

  for (const [index, [role, roleKind, prompt]] of [
    ['alpha', 'analyst', '只报告事实和时间线问题。'],
    ['beta', 'critic', '检查钩子和场面节奏。'],
  ].entries()) {
    const response = await request.post(`/api/projects/${projectId}/simulations/agents`, {
      data: {
        name: index === 0 ? '连续性审校' : '节奏编辑',
        role_kind: roleKind,
        persona_prompt: prompt,
        provider_route: `missing-provider-browser-gate-${role}`,
        max_requests: 8,
      },
    });
    expect(response.status()).toBe(201);
  }

  const externalRequests: string[] = [];
  page.on('request', (request) => {
    const hostname = new URL(request.url()).hostname;
    if (!['127.0.0.1', 'localhost'].includes(hostname)) externalRequests.push(request.url());
  });

  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  const switcher = page.getByTestId('project-switcher');
  await expect(switcher).toBeVisible();
  await switcher.getByRole('listbox', { name: '已有项目' }).getByRole('option', { name: new RegExp(name) }).click();
  await switcher.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);

  // MAIN rail has no separate 群聊 workspace. Rooms live in the existing
  // conversation page's second-column sidebar, like Hermes Desktop.
  const mainNav = page.getByRole('navigation', { name: '项目内容' });
  await expect(mainNav.getByRole('button', { name: '群聊', exact: true })).toHaveCount(0);
  await expect(mainNav.getByRole('button', { name: '对话', exact: true })).toBeVisible();
  const sidebar = page.getByTestId('conversation-panel');
  const groups = sidebar.getByRole('region', { name: '群聊' });
  await expect(groups).toBeVisible();
  await expect(groups.getByRole('button', { name: '新建作者群聊' })).toBeVisible();
  await expect(sidebar.getByRole('region', { name: '群聊推演室' })).toHaveCount(0);

  // First open a normal Agent conversation in the existing 对话 page so its
  // tab is already present in the same tab strip as the room we create below.
  await sidebar.getByRole('button', { name: /普通章节对话/ }).click();
  const workspace = page.getByRole('region', { name: '当前任务对话' });
  const tabStrip = workspace.getByRole('tablist');
  await expect(tabStrip.getByRole('tab', { name: /普通章节对话/ })).toHaveAttribute('aria-selected', 'true');

  // Start a group from 2–6 custom agents. A single member is not enough.
  await groups.getByRole('button', { name: '新建作者群聊' }).click();
  const dialog = page.getByRole('dialog', { name: '新建群聊' });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('群聊名称').fill('第三章会诊');
  await dialog.getByRole('checkbox', { name: '选择 连续性审校' }).check();
  await expect(dialog.getByRole('button', { name: '创建群聊' })).toBeDisabled();
  await dialog.getByRole('checkbox', { name: '选择 节奏编辑' }).check();
  await dialog.getByRole('button', { name: '创建群聊' }).click();
  await expect(dialog).toBeHidden();

  // The group room opens in the ordinary 对话 surface, not a landing page:
  // same <section aria-label=当前任务对话>, same WorkspaceTabBar, existing
  // PromptBar, room in the second-column group list with its selected state.
  await expect(workspace).toBeVisible();
  await expect(page.getByTestId('group-chat-workspace')).toHaveCount(0);
  await expect(tabStrip.getByRole('tab', { name: /普通章节对话/ })).toBeVisible();
  await expect(tabStrip.getByRole('tab', { name: /第三章会诊/ })).toHaveAttribute('aria-selected', 'true');
  await expect(sidebar.getByRole('button', { name: /第三章会诊/ })).toHaveAttribute('aria-current', 'true');
  await expect(workspace.getByRole('heading', { name: '第三章会诊' })).toBeVisible();
  await expect(workspace.getByText('2 个智能体')).toBeVisible();
  const composer = workspace.getByTestId('composer');
  await expect(composer).toBeVisible();
  await expect(composer.getByLabel('创作要求')).toBeVisible();
  await expect(composer.getByRole('button', { name: '发送' })).toBeDisabled();
  await expect(workspace.getByRole('region', { name: '当前任务对话' })).toHaveCount(0);

  // @ completion reuses the existing ComposerAutocomplete. The selected
  // recipient populates @name and is passed as mention_actor_ids on send.
  const input = composer.getByLabel('创作要求');
  await input.fill('@节');
  const option = composer.getByRole('option', { name: /节奏编辑/ });
  await expect(option).toBeVisible();
  await option.click();
  await expect(input).toHaveValue('@节奏编辑 ');
  const authorText = '@节奏编辑 第三章的转场是不是太快？';
  await input.fill(authorText);
  await composer.getByRole('button', { name: '发送' }).click();
  await expect(workspace.getByText(authorText, { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(workspace.getByRole('status').filter({ hasText: '发言中断' })).toBeVisible({ timeout: 10_000 });
  await expect(workspace.getByRole('button', { name: '重试未完成成员' })).toBeVisible();
  await expect(input).toHaveValue('');

  const rooms = (await (await request.get(`/api/projects/${projectId}/simulations`)).json()).rooms as Array<{
    group_id: string; title: string; room_mode: string; status: string;
  }>;
  expect(rooms).toHaveLength(1);
  expect(rooms[0].room_mode).toBe('group_chat');
  expect(rooms[0].status).toBe('failed');
  const roomId = rooms[0].group_id;
  const transcript = await request.get(`/api/projects/${projectId}/simulations/${roomId}/events`);
  expect(transcript.ok()).toBe(true);
  const events = (await transcript.json()).events as Array<{
    value: { event_type?: string; public_text?: string; mention_actor_ids?: string[] };
  }>;
  const authorRow = events.find(event => event.value.event_type === 'author_message');
  expect(authorRow?.value.public_text).toBe(authorText);
  expect(authorRow?.value.mention_actor_ids).toEqual([expect.any(String)]);
  expect(events.find(event => event.value.event_type === 'run_failed')).toBeTruthy();
  expect(events.some(event => event.value.event_type === 'actor_message')).toBe(false);

  // Retrying with the same unavailable provider stays honest: no fabricated
  // success may enter the transcript.
  await workspace.getByRole('button', { name: '重试未完成成员' }).click();
  await expect(workspace.getByRole('status').filter({ hasText: '仍未完成' })).toBeVisible({ timeout: 10_000 });
  const afterRetry = (await (await request.get(`/api/projects/${projectId}/simulations/${roomId}/events`)).json()).events as Array<{
    value: { event_type?: string };
  }>;
  expect(afterRetry.some(event => event.value.event_type === 'actor_message')).toBe(false);

  // Switch to the normal Agent conversation through the SAME tab strip (not
  // just the sidebar), then back to the group tab. This verifies room selection
  // yields to an ordinary tab and both keep their own body and input.
  await tabStrip.getByRole('tab', { name: /普通章节对话/ }).click();
  await expect(tabStrip.getByRole('tab', { name: /普通章节对话/ })).toHaveAttribute('aria-selected', 'true');
  await expect(workspace.getByTestId('group-chat-body')).toHaveCount(0);
  await expect(workspace.getByTestId('composer')).toBeVisible();
  await tabStrip.getByRole('tab', { name: /第三章会诊/ }).click();
  await expect(tabStrip.getByRole('tab', { name: /第三章会诊/ })).toHaveAttribute('aria-selected', 'true');
  await expect(workspace.getByTestId('group-chat-body')).toBeVisible();
  await expect(workspace.getByText(authorText, { exact: true })).toBeVisible();
  await expect(tabStrip.getByRole('tab', { name: /普通章节对话/ })).toBeVisible();

  // Rename keeps the room, transcript and tab identity; edits are rendered by
  // the room header and its ordinary-chat sidebar row.
  await workspace.getByRole('button', { name: '群聊设置' }).click();
  const settings = page.getByRole('dialog', { name: '群聊设置' });
  await settings.getByLabel('群聊名称').fill('第三章会诊 · 修订');
  await settings.getByRole('button', { name: '保存设置' }).click();
  await expect(settings).toBeHidden();
  await expect(workspace.getByTestId('group-chat-body').getByRole('heading', { name: '第三章会诊 · 修订' })).toBeVisible();
  await expect(tabStrip.getByRole('tab', { name: /第三章会诊 · 修订/ })).toHaveAttribute('aria-selected', 'true');
  await expect(sidebar.getByRole('button', { name: /第三章会诊 · 修订/ })).toBeVisible();
  await expect(workspace.getByText(authorText, { exact: true })).toBeVisible();

  // Disband confirms, closes the room tab and leaves the ordinary chat intact.
  await workspace.getByRole('button', { name: '群聊设置' }).click();
  await settings.getByRole('button', { name: '解散群聊' }).click();
  await settings.getByRole('button', { name: '确认解散' }).click();
  await expect(tabStrip.getByRole('tab', { name: /第三章会诊/ })).toHaveCount(0);
  await expect(sidebar.getByRole('region', { name: '群聊' }).getByRole('button', { name: '新建作者群聊' })).toBeVisible();
  const gone = await request.get(`/api/projects/${projectId}/simulations/${roomId}`);
  expect(gone.status()).toBe(404);
  expect(externalRequests).toEqual([]);
});
