import { expect, test, type Page } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';
import { mkdirSync, writeFileSync } from 'node:fs';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

/**
 * AC38：设备帧率实测（本机 headless Chromium，不作为跨机器性能承诺）。
 *
 * 采样页面 rAF 间隔：计划执行中的桌面视口 + 窄屏（390px）空闲。
 * 只守住明显病态的下限（p95 间隔不高于 120ms、最长不超过 400ms），原始间隔写进证据 JSON。
 */

const STUB_PORT = 4743;
const BACKEND_PORT = 4744;
const ANSWER = '雨夜资料要点：旧站台、未撑伞、来客在第七圈出现。';
const TITLE = '帧率采样';

const repoRoot = join(process.cwd(), '..');
const EVIDENCE = join(repoRoot, 'docs', 'implementation', 'evidence', 'hup');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

test.use({ actionTimeout: 20_000, viewport: { width: 1600, height: 960 } });
test.setTimeout(240_000);

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT, { AGENT_PLANS_ENABLED: '1' });
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 40);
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
      api_key: 'sk-frame-rate-canary',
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

async function sampleFrames(page: Page, durationMs: number): Promise<number[]> {
  return page.evaluate(
    (duration) =>
      new Promise<number[]>((resolve) => {
        const stamps: number[] = [];
        const started = performance.now();
        const tick = (now: number) => {
          stamps.push(now);
          if (now - started < duration) requestAnimationFrame(tick);
          else resolve(stamps);
        };
        requestAnimationFrame(tick);
      }),
    durationMs,
  );
}

function summarize(stamps: number[]): { frames: number; p50_ms: number; p95_ms: number; max_ms: number } {
  const intervals = stamps.slice(1).map((stamp, index) => stamp - stamps[index]);
  const sorted = [...intervals].sort((a, b) => a - b);
  const percentile = (value: number) => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * value))] ?? 0;
  return {
    frames: stamps.length,
    p50_ms: Math.round(percentile(0.5) * 100) / 100,
    p95_ms: Math.round(percentile(0.95) * 100) / 100,
    max_ms: Math.round((sorted[sorted.length - 1] ?? 0) * 100) / 100,
  };
}

test('计划执行与窄屏空闲的 rAF 间隔有实测记录', async ({ page }) => {
  const title = `${TITLE}-${Date.now().toString(36)}`;
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(created.status()).toBe(200);
  const sessionId = (await created.json()).id as string;
  const planTitle = '三步帧率计划';
  const makePlan = await backend.api.post(`/api/projects/${project}/agent/plans`, {
    data: {
      request_id: `frame-plan-${sessionId}`,
      session_id: sessionId,
      plan_id: `plan-frame-${sessionId}`,
      title: planTitle,
      goal: '连续执行三步，用于采样界面帧率。',
      steps: [1, 2, 3].map((index) => ({
        step_id: `step-${index}`,
        title: `第 ${index} 步`,
        instruction: `第 ${index} 步：写一句候选。`,
        depends_on: index > 1 ? [`step-${index - 1}`] : [],
        acceptance: [
          {
            criterion_id: 'candidate',
            verifier_id: 'plan.candidate_present',
            verifier_version: '1',
          },
        ],
      })),
    },
  });
  expect(makePlan.status()).toBe(200);
  const planId = (await makePlan.json()).plan.plan_id as string;
  let version = Number((await makePlan.json()).plan.control_version);
  const review = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/review`, {
    data: { expected_control_version: version, request_id: `frame-review-${planId}` },
  });
  expect(review.status()).toBe(200);
  version = Number((await review.json()).plan.control_version);
  const approved = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/approve`, {
    data: {
      expected_control_version: version,
      decision_id: `frame-approve-${planId}`,
      request_id: `frame-approve-${planId}`,
    },
  });
  expect(approved.status()).toBe(200);
  const executed = await backend.api.post(`/api/projects/${project}/agent/plans/${planId}/execute`);
  expect(executed.status()).toBe(200);

  await openSession(page, title);
  const card = page.getByRole('article', { name: `执行计划：${planTitle}` });
  await expect(card).toBeVisible({ timeout: 30_000 });
  const desktopFrames = await sampleFrames(page, 2500);
  const desktop = summarize(desktopFrames);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(250);
  const narrowFrames = await sampleFrames(page, 1500);
  const narrow = summarize(narrowFrames);
  await page.screenshot({ path: join(EVIDENCE, 'visual', 'frame-rate-390.png') });

  const report = {
    conditions: {
      shape: 'headless Chromium on this machine; isolated backend + stub provider (40ms chunks)',
      desktop: '1600x960 during the approved 3-step plan',
      narrow: '390x844 idle after the run',
    },
    desktop,
    narrow,
  };
  writeFileSync(join(EVIDENCE, '38-frame-rate.json'), `${JSON.stringify(report, null, 2)}\n`, 'utf-8');
  console.log(JSON.stringify(report));

  expect(desktop.frames).toBeGreaterThan(30);
  expect(desktop.p95_ms).toBeLessThanOrEqual(120);
  expect(desktop.max_ms).toBeLessThanOrEqual(400);
  expect(narrow.frames).toBeGreaterThan(20);
  expect(narrow.p95_ms).toBeLessThanOrEqual(120);
});
