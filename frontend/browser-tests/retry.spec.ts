import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

/**
 * 「重试」那颗按钮：一次失败的回合能不能被作者自己救回来。
 *
 * 这一格测两件事，都是 §8 第 3 条点名的形状：
 * ① provider 不可达是一个**显式状态**（`provider_unavailable` 要说出来，不许编一个空回答）；
 * ② 作者修好配置之后点重试，回合真的重跑并收尾成功 —— 而不是只能新开会话。
 *
 * 前两轮跨线用例（§40 拒绝、§41 取消）各逮到一个真缺陷，这条按同一个形状来写：
 * 屏幕上点，然后断服务端**真的收了**（状态码）与**真的重跑了**（终态与正文）。
 */

const STUB_PORT = 4645;
const DEAD_PORT = 4649;
const BACKEND_PORT = 4693;
const TITLE = '重试这一格';
const ANSWER = '灯灭了，她这才开口。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let scoped = '';

async function pointAt(port: number) {
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${port}/v1`,
      model: 'stub-writer',
      api_key: 'sk-retry-canary',
      timeout_seconds: 10,
    },
  });
  expect(configured.status()).toBe(200);
}

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 0);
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
  // 先指向一个没人听端口：这一次回合必须以「Provider 不可达」收场。
  await pointAt(DEAD_PORT);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

test('Provider 不可达说清楚是哪一格，改回配置后点重试真的重跑成功', async ({ page }) => {
  test.setTimeout(240_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, { data: { title: TITLE } });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill(TITLE);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: TITLE });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  await page.getByLabel('创作要求').fill('写一句灯塔熄灭之后');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  const failed = page.locator('[data-outcome="failed"]').first();
  await expect(failed, '连不上 Provider 时，回合没有停在显式的失败态').toBeVisible({ timeout: 90_000 });
  // 不许编答案：这一页这时候不能出现任何“回答已完成”的样子。
  await expect(page.locator('[data-outcome="succeeded"]')).toHaveCount(0);
  await expect(failed).toContainText('provider_unavailable');

  await pointAt(STUB_PORT);
  const retried = page
    .waitForResponse((res) => /\/retry$/.test(new URL(res.url()).pathname), { timeout: 20_000 })
    .catch(() => null);
  const retryButton = page.getByRole('button', { name: '重试', exact: true });
  await expect(retryButton, '失败那一行没给作者重试的机会').toBeVisible();
  await retryButton.click();
  const response = await retried;
  expect(response?.status(), '作者点重试被服务端挡回来了').toBeLessThan(400);

  // 修好配置之后**第一次**点重试就该把这回合救回来。曾经不是这样：重试带的是失败回合那份
  // 服务端配置快照，`resolve_agent_endpoint` 的配置漂移闸因此把每一次重试都拒成
  // 「Agent provider configuration changed; please retry」—— 一条重试永远满足不了的指令。
  const succeeded = page.locator('[data-outcome="succeeded"]').first();
  await expect(succeeded, '改回配置之后的第一次重试没有真的重跑成功').toContainText(ANSWER, { timeout: 60_000 });

  const durable = await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).text();
  expect(durable, '重试没有真的再发一次模型请求').toContain('"attempt":2');
  expect(durable, '重试那一跑又被配置挡回来了').not.toContain('configuration changed');
  const turn = (await (await backend.api.get(`/api/agent/sessions/${session.id}?project_id=${scoped}`)).json()) as {
    turns: Array<{ status: string; error_code: string | null }>;
  };
  expect(turn.turns.at(-1)?.status).toBe('succeeded');
  expect(turn.turns.at(-1)?.error_code, '成功收尾之后失败码还挂在回合上').toBeFalsy();
});

test('首条消息连接中断后保留输入，并用同一请求快照核对重试', async ({ page }) => {
  test.setTimeout(240_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    data: { title: '首连恢复这一格' },
  });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill('首连恢复这一格');
  const row = page.locator('#sidebar-task-list li').filter({ hasText: '首连恢复这一格' });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const requestBodies: Record<string, unknown>[] = [];
  await page.route(/\/api\/agent\/sessions\/[^/]+\/messages\?/, async (route) => {
    requestBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    if (requestBodies.length === 1) await route.abort('connectionreset');
    else await route.continue();
  });
  const originalText = '第一次发送时连接断开，请完整保留这句。';
  await page.getByLabel('创作要求').fill(originalText);
  await page.getByRole('button', { name: '发送', exact: true }).click();

  await expect(page.locator('#composer-error')).toContainText('发送结果待核对，已保留你的输入');
  await expect(page.getByLabel('创作要求')).toHaveValue(originalText);
  await expect(page.getByLabel('创作要求')).toHaveAttribute('readonly', '');
  await expect(page.getByRole('button', { name: '核对后重试' })).toBeVisible();

  await pointAt(STUB_PORT);
  const acceptedResponse = page.waitForResponse((response) =>
    /\/api\/agent\/sessions\/[^/]+\/messages\?/.test(response.url()),
  );
  await page.getByRole('button', { name: '核对后重试' }).click();
  expect((await acceptedResponse).status()).toBe(202);
  expect(requestBodies).toHaveLength(2);
  expect(requestBodies[1]).toEqual(requestBodies[0]);

  const succeeded = page.locator('[data-outcome="succeeded"]').first();
  await expect(succeeded).toContainText(ANSWER, { timeout: 60_000 });
  await expect(page.getByLabel('创作要求')).toHaveValue('');
  const events = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).json()) as {
    events: Array<{ type: string; turn_id?: string }>;
  };
  expect(events.events.filter((event) => event.type === 'run_queued')).toHaveLength(1);
});

test('服务端已接受但回执损坏时仍保留 request id 并幂等重试', async ({ page }) => {
  test.setTimeout(240_000);
  await pointAt(STUB_PORT);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    data: { title: '回执损坏恢复这一格' },
  });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill('回执损坏恢复这一格');
  const row = page.locator('#sidebar-task-list li').filter({ hasText: '回执损坏恢复这一格' });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const requestBodies: Record<string, unknown>[] = [];
  await page.route(/\/api\/agent\/sessions\/[^/]+\/messages\?/, async (route) => {
    requestBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    if (requestBodies.length === 1) {
      const accepted = await route.fetch();
      expect(accepted.status()).toBe(202);
      await route.fulfill({ response: accepted, body: '{' });
      return;
    }
    await route.continue();
  });
  const originalText = '服务端已入队，但浏览器无法读取回执。';
  await page.getByLabel('创作要求').fill(originalText);
  await page.getByRole('button', { name: '发送', exact: true }).click();

  await expect(page.locator('#composer-error')).toContainText('发送结果待核对，已保留你的输入');
  await expect(page.getByLabel('创作要求')).toHaveValue(originalText);
  await expect(page.getByLabel('创作要求')).toHaveAttribute('readonly', '');
  // The server accepted the first request despite its malformed response. Let that
  // already-running turn finish before retrying; while it runs, the send control is
  // correctly used to stop the turn.
  await expect(page.locator('[data-outcome="succeeded"]').first()).toContainText(ANSWER, { timeout: 60_000 });
  const retry = page.getByRole('button', { name: '核对后重试' });
  await expect(retry).toBeVisible();

  const replayedResponse = page.waitForResponse((response) =>
    /\/api\/agent\/sessions\/[^/]+\/messages\?/.test(response.url()),
  );
  await retry.click();
  expect((await replayedResponse).status()).toBeLessThan(400);
  expect(requestBodies).toHaveLength(2);
  expect(requestBodies[1]).toEqual(requestBodies[0]);

  await expect(page.getByLabel('创作要求')).toHaveValue('');
  const events = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).json()) as {
    events: Array<{ type: string; turn_id?: string }>;
  };
  expect(events.events.filter((event) => event.type === 'run_queued')).toHaveLength(1);
});

test('服务端已接受但返回 5xx 时仍用原 request id 核对结果', async ({ page }) => {
  test.setTimeout(240_000);
  await pointAt(STUB_PORT);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    data: { title: '提交后 5xx 恢复这一格' },
  });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill('提交后 5xx 恢复这一格');
  const row = page.locator('#sidebar-task-list li').filter({ hasText: '提交后 5xx 恢复这一格' });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const requestBodies: Record<string, unknown>[] = [];
  await page.route(/\/api\/agent\/sessions\/[^/]+\/messages\?/, async (route) => {
    requestBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    if (requestBodies.length === 1) {
      // 让真正的后端先持久化并排队，再模拟提交之后的事件发布/调度错误返回 500。
      const accepted = await route.fetch();
      expect(accepted.status()).toBe(202);
      await route.fulfill({ response: accepted, status: 500, body: JSON.stringify({ detail: 'post-commit error' }) });
      return;
    }
    await route.continue();
  });
  const originalText = '后端已经提交这一回合，但后续步骤返回 500。';
  await page.getByLabel('创作要求').fill(originalText);
  await page.getByRole('button', { name: '发送', exact: true }).click();

  await expect(page.locator('#composer-error')).toContainText('发送结果待核对，已保留你的输入');
  await expect(page.getByLabel('创作要求')).toHaveValue(originalText);
  await expect(page.getByLabel('创作要求')).toHaveAttribute('readonly', '');
  await expect(page.locator('[data-outcome="succeeded"]').first()).toContainText(ANSWER, { timeout: 60_000 });
  const retry = page.getByRole('button', { name: '核对后重试' });
  await expect(retry).toBeVisible();

  const replayedResponse = page.waitForResponse((response) =>
    /\/api\/agent\/sessions\/[^/]+\/messages\?/.test(response.url()),
  );
  await retry.click();
  expect((await replayedResponse).status()).toBeLessThan(400);
  expect(requestBodies).toHaveLength(2);
  expect(requestBodies[1]).toEqual(requestBodies[0]);

  await expect(page.getByLabel('创作要求')).toHaveValue('');
  const events = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).json()) as {
    events: Array<{ type: string; turn_id?: string }>;
  };
  expect(events.events.filter((event) => event.type === 'run_queued')).toHaveLength(1);
});
