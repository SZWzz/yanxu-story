import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

/**
 * 界面上那个「授权模式」开关是不是真的接着网关。
 *
 * 它不是一段样式：Composer 里的授权图标面板每次换档都会 PATCH 会话，
 * 而服务端按会话那一格决定下一笔写要不要停下来问作者。§8 第 3 条说的「作者审批」包含
 * 「作者能把审批这道闸自己调档」这一层，此前屏幕上从来没测过：
 * 词汇与路由已由 §42 / §41.1 的守卫核过是一致的，但「一致」不等于「按下去有用」。
 *
 * 用的是 `propose_agent_memory` 这一笔：`ask` 下它必须弹卡（approval.spec.ts 证的那一侧），
 * `auto` 下它是低风险 propose 动作 —— 这一条证的是**换了档之后行为真的换了**。
 * 桩回答不是真实 Provider 可用性（那格归 `p10_provider_canary.py`，未授权不跑）。
 */

const STUB_PORT = 4644;
const BACKEND_PORT = 4683;
const TITLE = '自动执行这一格';
const CONTENT = '作者喜欢短句-自动执行面';
const ANSWER = '记下了。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let scoped = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  const planFile = join(tmpdir(), `auto-tool-plan-${process.pid}.json`);
  writeFileSync(
    planFile,
    JSON.stringify([[{ id: 'call_mem_auto', function: { name: 'propose_agent_memory', arguments: { kind: 'workflow', content: CONTENT, layer: 'project' } } }]]),
    'utf-8',
  );
  backend = await startIsolatedBackend(BACKEND_PORT);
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
  scoped = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-mode-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

async function candidateCount(): Promise<number> {
  const face = (await (await backend.api.get(`/api/agent/memory?project_id=${scoped}&limit=50`)).json()) as {
    layers?: { project?: { entries?: { id: string }[] } };
  };
  return (face.layers?.project?.entries ?? []).length;
}

test('界面切到「自动执行」：PATCH 被收下、服务端记住这一档，下一笔低风险写就不再弹卡', async ({ page }) => {
  test.setTimeout(180_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    // 新会话默认已是 auto（DEV-20261011-001）；这条用例量的是「换档」，
    // 所以把起点显式钉在 ask 上。
    data: { title: TITLE, authorization_mode: 'ask' },
  });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string; authorization_mode?: string };
  expect(session.authorization_mode, '起点应为显式 ask，否则换档无从测起').toBe('ask');

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, TITLE);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: TITLE });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await page.setViewportSize({ width: 375, height: 667 });
  const modeTrigger = page.getByTestId('authorization-mode-trigger');
  await expect(modeTrigger).toHaveAttribute('aria-label', '授权模式：请求批准');
  await modeTrigger.click();
  const modePanel = page.getByRole('dialog', { name: '授权模式' });
  const panelBounds = await modePanel.boundingBox();
  expect(panelBounds, '授权面板没有显示').not.toBeNull();
  expect(panelBounds!.x).toBeGreaterThanOrEqual(0);
  expect(panelBounds!.x + panelBounds!.width).toBeLessThanOrEqual(375);
  expect(panelBounds!.y).toBeGreaterThanOrEqual(0);
  expect(panelBounds!.y + panelBounds!.height).toBeLessThanOrEqual(667);

  const patched = page
    .waitForResponse((res) => /\/authorization$/.test(new URL(res.url()).pathname), { timeout: 20_000 })
    .catch(() => null);
  await modePanel.getByText('帮我批准', { exact: true }).click();
  expect((await patched)?.status(), '界面上切授权模式被服务端挡回来了').toBe(200);
  await expect(modeTrigger).toHaveAttribute('aria-label', '授权模式：帮我批准');

  // 以服务端为准，不以界面那个高亮为准。
  const listed = (await (await backend.api.get(`/api/agent/sessions/${session.id}?project_id=${scoped}`)).json()) as {
    session?: { authorization_mode?: string };
    authorization_mode?: string;
  };
  const modeNow = listed.session?.authorization_mode ?? listed.authorization_mode;
  expect(modeNow, '切档 200 了但服务端记的还是旧值').toBe('auto');

  await page.getByLabel('创作要求').fill('记一条记忆');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  await expect(page.locator('[data-outcome="succeeded"]').first(), '自动执行这一档下回合没有正常收尾').toBeVisible({
    timeout: 60_000,
  });
  // 换档的效果：这一笔没有停下来问作者（`ask` 下同样的输入会停在 waiting —— 那条在 approval.spec.ts 里）。
  await expect(page.locator('[data-outcome="waiting"]')).toHaveCount(0);
  expect(await candidateCount(), '自动执行的那一笔没落地').toBe(1);
});
