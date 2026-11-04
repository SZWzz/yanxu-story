import { expect, test, type Page } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';
import { mkdirSync } from 'node:fs';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

/**
 * AC21：生产路径的 rejected 步骤在界面上出现「按允许重试这一步」，点击后真的新建一次
 * 执行（新 binding），而不是一个只在测试里存在的状态。
 *
 * 传输替身是固定短文本；计划声明的判据是 `plan.candidate_min_chars`（500 字），
 * 所以第一次执行必然 rejected，重试后的第二次也必然再次 rejected —— 正好验证
 * 「重试入口跟着 rejected 反复出现」，而不需要伪造成成功。
 */

const STUB_PORT = 4733;
const BACKEND_PORT = 4734;
const ANSWER = '太短。';
const TITLE = '计划退回重试';

const repoRoot = join(process.cwd(), '..');
const EVIDENCE = join(repoRoot, 'docs', 'implementation', 'evidence', 'hup', 'visual');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

test.use({ actionTimeout: 20_000, viewport: { width: 1600, height: 960 } });
test.setTimeout(240_000);

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT, { AGENT_PLANS_ENABLED: '1' });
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
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  mkdirSync(EVIDENCE, { recursive: true });
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-plan-rejected-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

async function openSession(page: Page, title: string): Promise<void> {
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话' }).click();
  const search = page.getByRole('searchbox', { name: '搜索对话' });
  await expect(search).toBeVisible();
  await search.fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
}

test('rejected 步骤显示重试入口，点击后真的新建一次执行', async ({ page }) => {
  const title = `${TITLE}-${Date.now().toString(36)}`;
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(created.status()).toBe(200);
  const sessionId = (await created.json()).id as string;
  const planTitle = '写一段长候选';
  const makePlan = await backend.api.post(`/api/projects/${project}/agent/plans`, {
    data: {
      request_id: `reject-plan-${sessionId}`,
      session_id: sessionId,
      plan_id: `plan-rejected-${sessionId}`,
      title: planTitle,
      goal: '产出一段至少 500 字的候选正文，交给作者查看。',
      steps: [
        {
          step_id: 'draft',
          title: '写候选',
          instruction: '写一段至少 500 字的候选正文。',
          acceptance: [
            {
              criterion_id: 'long-enough',
              verifier_id: 'plan.candidate_min_chars',
              verifier_version: '1',
              config: { min_chars: 500 },
            },
          ],
        },
      ],
    },
  });
  expect(makePlan.status()).toBe(200);
  const planId = (await makePlan.json()).plan.plan_id as string;
  let version = Number((await makePlan.json()).plan.control_version);
  const review = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/review`, {
    data: { expected_control_version: version, request_id: `review-${planId}` },
  });
  expect(review.status()).toBe(200);
  version = Number((await review.json()).plan.control_version);
  const approved = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/approve`, {
    data: {
      expected_control_version: version,
      decision_id: `approve-${planId}`,
      request_id: `approve-${planId}`,
    },
  });
  expect(approved.status()).toBe(200);
  const executed = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/execute`);
  expect(executed.status()).toBe(200);

  await openSession(page, title);
  const card = page.getByRole('article', { name: `执行计划：${planTitle}` });
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(card).toContainText('被拒绝', { timeout: 120_000 });
  const retry = card.getByRole('button', { name: '按允许重试这一步' });
  await expect(retry).toBeVisible();
  await page.screenshot({ path: join(EVIDENCE, 'plan-rejected-retry-1600.png') });

  const steps = async () => {
    const response = await backend.api.get(`/api/projects/${project}/agent/plans/${planId}/steps`);
    expect(response.status()).toBe(200);
    return ((await response.json()).steps as Array<{ binding_id: string; state: string }>)[0];
  };
  const before = await steps();
  expect(before.state).toBe('rejected');

  await retry.click();
  await expect(page.getByTestId('plan-panel').getByRole('status')).toContainText(
    '已为这一步新建一次执行',
  );
  await expect
    .poll(async () => (await steps()).binding_id, { timeout: 60_000, intervals: [500, 1000, 2000] })
    .not.toBe(before.binding_id);
  // 替身仍返回短文本：新的那次执行还是 rejected，重试入口继续可用（不是一次性假状态）。
  await expect
    .poll(async () => (await steps()).state, { timeout: 120_000, intervals: [500, 1000, 2000] })
    .toBe('rejected');
  await expect(card.getByRole('button', { name: '按允许重试这一步' })).toBeVisible();
});
