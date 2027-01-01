import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.use({ hasTouch: true });

test('多位智能体和长对话列表保持独立可点，群聊入口和新建菜单不被压住', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  const id = 'many-writers-' + Date.now();
  const name = '长列表 ' + id;
  expect((await request.post('/api/story/projects', { data: { project_id: id, name } })).ok()).toBe(true);
  for (let i = 1; i <= 12; i++) {
    const agent = await request.post(`/api/projects/${id}/simulations/agents`, {
      data: {
        name: `编辑第${i}位`, persona_prompt: '查阅时间线。', role_kind: 'analyst',
        provider_route: 'disabled-browser-route', max_requests: 1,
      },
    });
    expect(agent.status()).toBe(201);
    expect((await request.post('/api/agent/sessions?project_id=' + id, {
      data: { title: '写作计划 ' + id + ' 任务第' + i + '章' },
    })).ok()).toBe(true);
  }
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  const switcher = page.getByTestId('project-switcher');
  await switcher.getByRole('option', { name: new RegExp(name) }).click();
  await switcher.getByRole('button', { name: '切换项目' }).click();
  const panel = page.getByTestId('conversation-panel');
  await expect(panel.getByText('编辑第1位')).toBeAttached();
  await expect(panel.getByTestId('sidebar-task-select')).toHaveCount(12);

  for (const [width, height] of [[1366, 768], [320, 568]]) {
    await page.setViewportSize({ width, height });
    const expand = page.getByRole('button', { name: '展开任务侧栏' });
    // The layout reacts to a resize asynchronously. Wait for the drawer mode
    // before opening it instead of sampling the previous desktop frame.
    if (width === 320) await expand.click();
    const groups = panel.getByRole('button', { name: '新建作者群聊' });
    await expect(groups).toBeInViewport({ ratio: 1 });
    const tasks = panel.locator('#sidebar-task-list');
    const agents = panel.getByRole('button', { name: /^编辑第/ });
    await expect(agents).toHaveCount(12);
    const bottom = await tasks.evaluate(element => element.getBoundingClientRect().bottom);
    expect.soft(await agents.first().evaluate(el => el.getBoundingClientRect().top)).toBeGreaterThanOrEqual(bottom);
    for (const row of [agents.first(), agents.last(), panel.getByTestId('sidebar-task-select').first()]) {
      await row.scrollIntoViewIfNeeded();
      await expect.soft(row).toBeInViewport({ ratio: 0.99 });
      await expect.soft(groups).toBeInViewport({ ratio: 0.99 });
      const hit = await row.evaluate(el => {
        const box = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(box.x + 16, box.y + box.height / 2));
      });
      expect.soft(hit).toBe(true);
    }
    const create = panel.getByRole('button', { name: /选择智能体/ });
    await create.click();
    const menu = panel.getByRole('menu', { name: '选择新建对话所属智能体' });
    await expect.soft(menu).toBeInViewport({ ratio: 1 });
    await expect.soft(menu.getByRole('menuitemradio').first()).toBeFocused();
    await page.keyboard.press('End');
    await expect.soft(menu.getByRole('menuitem', { name: /新建自定义智能体/ })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
    await expect(create).toBeFocused();
  }
});
