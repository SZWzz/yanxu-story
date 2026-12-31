import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

/**
 * 作者按「取消」这一格：它是 AGENTS.md 要求的那个显式状态之一（取消必须是一个状态，
 * 不是「什么也没发生」）。服务层早就有取消的用例，但它们直接调 `service.cancel(...)`，
 * 不经过 HTTP —— 和 §40 那个「拒绝拿到 400」是同一个盲区：两侧各自绿，线没人走。
 *
 * 准备提交和运行回合共用中止按钮。桩用 `--delay` 延迟回答，等时间线显示运行中的回合再中止。
 */

const STUB_PORT = 4643;
const BACKEND_PORT = 4673;
const ANSWER = '灯塔转完第七圈的时候，她开口了。';
const TITLE = '取消这一格';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let scoped = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 6);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${STUB_PORT}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  scoped = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-cancel-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

test('进行中的回合：按下取消，服务端收下并停在「已取消」，不会被当成回答完成', async ({ page }) => {
  test.setTimeout(180_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, { data: { title: TITLE } });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, TITLE);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: TITLE });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  await page.getByLabel('创作要求').fill('写一段夜里的灯塔');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  await expect(page.locator('[data-turn][data-outcome="running"]'), '时间线没有显示运行中的回合').toBeVisible({
    timeout: 60_000,
  });
  const cancel = page.getByRole('button', { name: '中止当前请求', exact: true });
  await expect(cancel, '运行中的回合没有显示中止按钮').toBeVisible({ timeout: 60_000 });

  const response = page
    .waitForResponse((res) => /\/turns\/[^/]+\/cancel$/.test(new URL(res.url()).pathname), { timeout: 20_000 })
    .catch(() => null);
  await cancel.click();
  // 这一条以前拿到的是 400「Invalid HTTP request received」—— 界面把动作名大写当成 HTTP 方法发了出去。
  expect((await response)?.status(), '作者按下取消被服务端挡回来了').toBe(200);

  await expect(page.locator('[data-outcome="canceled"]').first(), '取消之后回合没停在「已取消」').toBeVisible({
    timeout: 60_000,
  });
  // durable 那一面：取消是一个被记下来的状态，不是「什么也没发生」。
  const rows = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).json()) as {
    events?: { type?: string }[];
  };
  const types = (rows.events ?? []).map((row) => String(row.type ?? ''));
  expect(types.filter((type) => type.includes('cancel')).length, '取消没有落到 durable 事件里').toBeGreaterThanOrEqual(1);
  // 取消不是回答完成：那一页不许把桩的整句当成已完成的正文交给作者。
  expect(await page.locator('[data-outcome="succeeded"]').count(), '取消的回合被记成了成功').toBe(0);
});
