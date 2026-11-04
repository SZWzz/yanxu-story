import { expect, test } from '@playwright/test';

import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

/**
 * AC22：SSE 断线重连后，Plan 控制变化仍经**现有 session 流**到达。
 *
 * 这里用真实进程重启（SIGKILL + 重新拉起）制造断线，而不是 Playwright 路由拦截长连接
 * （拦截会把事件缓冲住，无法证明送达）。后端同一 vault/DB，Plan 与事件都是持久事实。
 */

const BACKEND_PORT = 4731;
let backend: IsolatedBackend;
let project = '';

test.use({ viewport: { width: 1600, height: 960 } });
test.setTimeout(180_000);

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT, { AGENT_PLANS_ENABLED: '1' });
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
});

test.afterAll(async () => {
  await backend?.stop();
});

test('进程重启后 session 流重连，批准事件仍驱动计划卡', async ({ page }) => {
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title: '重启重连' },
  });
  expect(created.status()).toBe(200);
  const sessionId = (await created.json()).id as string;

  const planResponse = await backend.api.post(`/api/projects/${project}/agent/plans`, {
    data: {
      session_id: sessionId,
      title: '重启重连计划',
      goal: '重启后仍能看到批准。',
      steps: [{ title: '读资料', instruction: '只读。' }],
      request_id: 'restart-create',
    },
  });
  expect(planResponse.status(), await planResponse.text()).toBe(200);
  let plan = (await planResponse.json()).plan as { plan_id: string; control_version: number };
  const reviewed = await backend.api.post(
    `/api/projects/${project}/agent/plans/${plan.plan_id}/review`,
    { data: { expected_control_version: plan.control_version, request_id: 'restart-review' } },
  );
  expect(reviewed.status(), await reviewed.text()).toBe(200);
  plan = (await reviewed.json()).plan;

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill('重启重连');
  const row = page.locator('#sidebar-task-list li').filter({ hasText: '重启重连' });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();

  const card = page.getByRole('article', { name: '执行计划：重启重连计划' });
  await expect(card).toBeVisible();
  await expect(card).toContainText('待你确认');

  // 真实进程丢失 + 重新拉起：SSE 断开，hook 按退避重连到同一会话。
  await backend.restart();
  await expect(page.getByTestId('stream-status')).toContainText('已连接', { timeout: 60_000 });

  const approved = await backend.api.post(
    `/api/projects/${project}/agent/plans/${plan.plan_id}/approve`,
    {
      data: {
        expected_control_version: plan.control_version,
        request_id: 'restart-approve',
        decision_id: 'restart-approval',
      },
    },
  );
  expect(approved.status(), await approved.text()).toBe(200);

  // 没有 4s 主轮询；事件由重连后的 session 流送达。
  await expect(card).toContainText('已批准', { timeout: 15_000 });
});
