import { expect, test, type Page } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { evidenceDir } from './evidence';

/**
 * AC20：计划批准**不**替代具体工具批准。
 *
 * 计划步骤里的 `write_file`（ask 模式，会话默认）先挂起：作者在 Plan 卡里看到具体预览，
 * 批准之前磁盘上没有文件；点「批准并继续」后同一 checkpoint 恢复，写入最多一次，步骤
 * 产出/验收/计划完成。桩只替换 Provider 传输（tool-plan 文件），网关/审批/存储都是真实代码。
 */

const STUB_PORT = 4753;
const BACKEND_PORT = 4754;
const TITLE = '步骤具体审批';
const CONTENT = '计划步骤在作者批准后写入的内容。';
const ANSWER = '已按批准写入。';
const RELATIVE = 'notes/plan-approved.md';

const repoRoot = join(process.cwd(), '..');
const EVIDENCE = evidenceDir('hup', 'visual');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

test.use({ actionTimeout: 20_000, viewport: { width: 1600, height: 960 } });
test.setTimeout(240_000);

test.beforeAll(async () => {
  const planFile = join(tmpdir(), `plan-step-approval-${process.pid}.json`);
  writeFileSync(
    planFile,
    JSON.stringify([
      [
        {
          id: 'call_plan_write_1',
          function: { name: 'write_file', arguments: { path: RELATIVE, content: CONTENT } },
        },
      ],
      null,
    ]),
    'utf-8',
  );
  backend = await startIsolatedBackend(BACKEND_PORT, { AGENT_PLANS_ENABLED: '1' });
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 0, planFile);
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
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-plan-step-approval-canary',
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

test('计划步骤的具体写入在批准前不落盘，批准后恢复并完成', async ({ page }) => {
  const title = `${TITLE}-${Date.now().toString(36)}`;
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title, authorization_mode: 'ask' },
  });
  expect(created.status()).toBe(200);
  const sessionId = (await created.json()).id as string;
  const planTitle = '写一个已批准的文件';
  const makePlan = await backend.api.post(`/api/projects/${project}/agent/plans`, {
    data: {
      request_id: `step-approval-plan-${sessionId}`,
      session_id: sessionId,
      plan_id: `plan-step-approval-${sessionId}`,
      title: planTitle,
      goal: '把一句话写进 notes/plan-approved.md。',
      steps: [
        {
          step_id: 'draft',
          title: '写文件',
          instruction: `把「${CONTENT}」写进 ${RELATIVE}，然后说明一句。`,
          acceptance: [
            {
              criterion_id: 'candidate',
              verifier_id: 'plan.candidate_present',
              verifier_version: '1',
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
  expect((await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/execute`)).status()).toBe(200);

  await openSession(page, title);
  const card = page.getByRole('article', { name: `执行计划：${planTitle}` });
  await expect(card).toBeVisible({ timeout: 30_000 });
  // 具体审批复用现有 Timeline 卡（planstep 回合就是这一步的产品投影）。
  const approveButton = page.getByRole('button', { name: '批准', exact: true });
  await expect(approveButton).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole('group', {name: '待确认：写入文件'}).getByRole('heading', {name: /允许.*写入文件「plan-approved\.md」/})).toBeVisible();
  await expect(card.getByRole('list', { name: '计划步骤' })).toContainText('等待作者批准');
  const pendingSteps = await backend.api.get(`/api/projects/${project}/agent/plans/${planId}/steps`);
  expect(pendingSteps.ok()).toBe(true);
  expect((await pendingSteps.json()).steps).toMatchObject([
    { step_id: 'draft', state: 'claimed', run_status: 'suspended' },
  ]);
  const target = join(backend.vault, RELATIVE);
  expect(existsSync(target)).toBe(false);
  await page.screenshot({ path: join(EVIDENCE, 'plan-step-approval-1600.png') });

  await approveButton.click();
  await expect
    .poll(
      async () => {
        const response = await backend.api.get(`/api/projects/${project}/agent/plans/${planId}`);
        return (await response.json()).plan.status as string;
      },
      { timeout: 120_000, intervals: [500, 1000, 2000] },
    )
    .toBe('completed');
  await expect(card).toContainText('已完成', { timeout: 60_000 });
  expect(existsSync(target)).toBe(true);
  expect(readFileSync(target, 'utf-8')).toBe(CONTENT);
  const steps = await backend.api.get(`/api/projects/${project}/agent/plans/${planId}/steps`);
  const rows = (await steps.json()).steps as Array<{ state: string; artifact_id: string }>;
  expect(rows.map((row) => row.state)).toEqual(['accepted']);
  expect(rows[0].artifact_id).not.toBe('');

  // 同一笔具体操作不会再问一次。
  await expect(page.getByRole('button', { name: '批准', exact: true })).toHaveCount(0);
});
