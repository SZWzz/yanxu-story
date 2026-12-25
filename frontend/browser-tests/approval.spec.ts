import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

/**
 * 验收 3 的「作者审批」那一面，第一次在屏幕上测。
 *
 * 此前它只有服务层与跨树实测（契约探针的 approval 场景、旧库的 `resume.tool_pairing`）加 jsdom
 * 单测（`Timeline.test.tsx`）—— 没有一条用例证明「作者看见卡片 → 点批准 → 那一笔真的执行，而且
 * 只执行一次」。缺口卡在量具上：桩的 CLI 过去把工具计划写死成空列表，浏览器里根本发不出一笔
 * 需要审批的调用。计划文件走 `--tool-plan-file`（`tests/stub_openai_server.py`），会话默认就是
 * `ask`，所以批准这道作者动作是产品路径，不是被夹具造出来的。
 *
 * 桩回答不是真实 Provider 可用性 —— 那一格归 `scripts/p10_provider_canary.py`，没授权就不跑。
 * 下面那个 describe 测的是「按下拒绝」：这条路在本用例第一次跑的时候是坏的（界面发 `deny`、
 * API 只收 `reject`，作者每按一次拿到 400，卡片永远挂在等待），修词汇 + 线级守卫之后才算真被测到。
 * 审批过期（TTL）那一格在 `approval-expiry.spec.ts` 里（拨临时 vault 的时钟，不开产品配置后门）。
 */

const STUB_PORT = 4641;
const BACKEND_PORT = 4652;
const TITLE = '审批这一格';
const CONTENT = '作者喜欢短句-审批面';
const ANSWER = '好的，记下了。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let scoped = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  // 每请求一笔：第一笔要作者批准，批准之后计划用完 → 回正文，回合才能收尾。
  const planFile = join(tmpdir(), `approval-tool-plan-${process.pid}.json`);
  writeFileSync(
    planFile,
    JSON.stringify([[{ id: 'call_mem_1', function: { name: 'propose_agent_memory', arguments: { kind: 'workflow', content: CONTENT, layer: 'project' } } }]]),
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
      api_key: 'sk-approval-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

/** 项目约定那一层：批准之前必须是空的，之后必须恰好一条。 */
async function candidateIds(): Promise<string[]> {
  const face = (await (await backend.api.get(`/api/agent/memory?project_id=${scoped}&limit=50`)).json()) as {
    layers?: { project?: { entries?: { id: string }[] } };
  };
  return (face.layers?.project?.entries ?? []).map((item) => item.id);
}

test('审批卡：批准之前一笔都不落库，点下去之后那条记忆恰好出现一次', async ({ page }) => {
  test.setTimeout(180_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    // 审批用例显式使用 ask；普通新会话的默认模式是 auto。
    data: { title: TITLE, authorization_mode: 'ask' },
  });
  expect(created.status()).toBe(200);
  const session = (await created.json()) as { id: string };

  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, TITLE);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: TITLE });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const sent = page.waitForRequest(
    (req) => req.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(req.url()).pathname),
  );
  await page.getByLabel('创作要求').fill('记一条记忆');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  expect(new URL((await sent).url()).pathname.split('/')[4]).toBe(session.id);

  const waiting = page.locator('[data-outcome="waiting"]');
  await expect(waiting, '回合没有停在等待作者批准').toBeVisible({ timeout: 60_000 });
  const detail = page.getByTestId('interaction-detail');
  await expect(detail).toHaveAttribute('aria-label', '等待批准的操作');
  const dockBox = await page.getByTestId('approval-dock').boundingBox();
  const cardBox = await detail.boundingBox();
  if (!dockBox || !cardBox) throw new Error('审批卡片或其停靠区域没有布局尺寸');
  expect(Math.abs(
    (cardBox.x + cardBox.width / 2) - (dockBox.x + dockBox.width / 2),
  )).toBeLessThan(2);
  // 「一个看不见效果的批准就是橡皮图章」—— 卡片必须写出它是哪一笔调用、要写什么。
  await expect(detail).toContainText('propose_agent_memory');
  await expect(detail).toContainText(CONTENT);
  // 批准之前那一笔不许已经落地：卡片在、账上没有。
  expect(await candidateIds()).toEqual([]);

  const turnId = (await waiting.getAttribute('data-turn')) ?? '';
  expect(turnId, '等待批准那一行没带 turn id').not.toBe('');
  await page.getByTestId('interaction-detail').getByRole('button', { name: '批准', exact: true }).click();

  await expect(page.locator('[data-outcome="succeeded"]').first(), '批准之后回合没有续跑完成').toBeVisible({
    timeout: 60_000,
  });
  await expect.poll(async () => (await candidateIds()).length, '批准之后没有落成候选').toBe(1);
  const written = await candidateIds();

  // 作者看得见的那一条：项目约定那一层里就是这一句，而不是别的什么。
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Agent 记忆', exact: true }).click();
  await expect(page.getByTestId('memory-layer-project-row').filter({ hasText: CONTENT })).toHaveCount(1);

  // 硬重放一次批准（绕开界面直接再 POST 那一回合）：不许写第二笔，也不许 5xx。
  const replay = await backend.api.post(
    `/api/agent/sessions/${session.id}/turns/${turnId}/interaction?project_id=${scoped}`,
    { data: { approved: true, decision: 'approve' } },
  );
  expect(replay.status()).toBeLessThan(500);
  expect(await candidateIds()).toEqual(written);
});

test.describe('作者按下拒绝之后', () => {
  /**
   * 「拒过不再问」是宿主对作者承诺的那一半：按一次拒绝却再收到一次同样的审批提示，
   * 等于把作者的拒绝吞掉。这一格此前只有服务层证据（网关那条 declined 短路），
   * 屏幕上没人测过。要一个新的桩进程才行：工具计划是按请求索引的，同一个桩已经用完那一笔。
   */
  const STUB_PORT = 4642;
  const BACKEND_PORT = 4663;
  const DENY_CONTENT = '作者讨厌冗余的形容词-拒绝面';

  let denyStub: ChildProcess;
  let denyBackend: IsolatedBackend;
  let denyProject = '';

  test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

  test.beforeAll(async () => {
    const planFile = join(tmpdir(), `deny-tool-plan-${process.pid}.json`);
    writeFileSync(
      planFile,
      JSON.stringify([[{ id: 'call_mem_deny', function: { name: 'propose_agent_memory', arguments: { kind: 'workflow', content: DENY_CONTENT, layer: 'project' } } }]]),
      'utf-8',
    );
    denyBackend = await startIsolatedBackend(BACKEND_PORT);
    denyStub = startStubProvider(repoRoot, STUB_PORT, '那就不记了。', 0, planFile);
    const deadline = Date.now() + 30_000;
    for (;;) {
      try {
        if ((await denyBackend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
      } catch {
        // still starting
      }
      if (Date.now() > deadline) throw new Error(`deny stub never answered on ${STUB_PORT}`);
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    denyProject = (await (await denyBackend.api.get('/api/config')).json()).story.projectId;
    const configured = await denyBackend.api.put(`/api/story/model-settings?project_id=${denyProject}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
        model: 'stub-writer',
        api_key: 'sk-deny-canary',
        timeout_seconds: 30,
      },
    });
    expect(configured.status()).toBe(200);
  });

  test.afterAll(async () => {
    denyStub?.kill('SIGTERM');
    await denyBackend?.stop();
  });

  async function durableTypes(sessionId: string): Promise<string[]> {
    const rows = (await (await denyBackend.api.get(`/api/agent/sessions/${sessionId}/events?after=0`)).json()) as {
      events?: { type?: string }[];
    };
    return (rows.events ?? []).map((row) => String(row.type ?? ''));
  }

  async function candidates(): Promise<string[]> {
    const face = (await (await denyBackend.api.get(`/api/agent/memory?project_id=${denyProject}&limit=50`)).json()) as {
      layers?: { project?: { entries?: { id: string }[] } };
    };
    return (face.layers?.project?.entries ?? []).map((item) => item.id);
  }

  test('拒绝之后那一笔既不执行也不再问，屏幕上也不留第二次批准的机会', async ({ page }) => {
    test.setTimeout(180_000);
    const created = await denyBackend.api.post(`/api/agent/sessions?project_id=${denyProject}`, {
      data: { title: '拒绝这一格', authorization_mode: 'ask' },
    });
    expect(created.status()).toBe(200);
    const session = (await created.json()) as { id: string };

    await page.goto(`${denyBackend.origin}/`);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await fillSidebarSearch(page, '拒绝这一格');
    const row = page.locator('#sidebar-task-list li').filter({ hasText: '拒绝这一格' });
    await expect(row).toHaveCount(1);
    await row.getByTestId('sidebar-task-select').click();
    await expect(page.getByTestId('stream-status')).toContainText('已连接');

    await page.getByLabel('创作要求').fill('记一条记忆');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const waiting = page.locator('[data-outcome="waiting"]');
    await expect(waiting, '回合没有停在等待作者批准').toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId('interaction-detail')).toContainText(DENY_CONTENT);
    expect(await candidates()).toEqual([]);

    const denyResponse = page
      .waitForResponse((res) => /\/interaction$/.test(new URL(res.url()).pathname), { timeout: 20_000 })
      .catch(() => null);
    await page.getByTestId('interaction-detail').getByRole('button', { name: '拒绝', exact: true }).click();
    // 线级契约那一格（tests/agent_runtime/test_interaction_wire_contract.py）钉的是词汇，
    // 这一行钉的是症状：作者按下拒绝之后不许拿到一个 400 —— 那等于按钮没接上任何东西。
    expect((await denyResponse)?.status(), '作者按下拒绝被服务端挡回来了').toBe(200);

    // 服务层那一格（test_core_service_flow 的 declined 用例）说的是：拒绝**不炸回合**，
    // 那一笔以错误结果回到模型，模型再说下一句。屏幕上看见的就是这条链路。
    await expect(page.locator('[data-outcome="succeeded"]').first(), '拒绝之后回合没有正常收尾').toBeVisible({
      timeout: 60_000,
    });
    await expect(page.getByRole('button', { name: '批准', exact: true })).toHaveCount(0);
    // 只问过一次：拒后又问等于把作者的拒绝吞掉。
    await expect
      .poll(async () => (await durableTypes(session.id)).filter((t) => t === 'approval_required').length,
        '拒绝之后又出现了一张审批卡')
      .toBe(1);
    const types = await durableTypes(session.id);
    expect(types.filter((t) => t === 'tool_finished')).toHaveLength(1);
    const rows = (await (await denyBackend.api.get(`/api/agent/sessions/${session.id}/events?after=0`)).json()) as {
      events?: { type?: string; payload?: Record<string, unknown> }[];
    };
    const finished = (rows.events ?? []).filter((row) => row.type === 'tool_finished');
    expect(JSON.stringify(finished[0]?.payload ?? {}), '被拒的那一笔没把拒绝说给模型听').toContain('拒绝');
    // 但那一笔确实没执行：一条候选都没落。
    expect(await candidates()).toEqual([]);
  });
});
