import { expect, test, type Page } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';
import { mkdirSync } from 'node:fs';

import { chooseComposerCommand } from './composerCommands';
import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

/**
 * HUP-09/10/11：作者在现有任务对话里拟定 → 编辑 → 审阅 → 批准 → 看进度/产物。
 *
 * 传输替身只是一个本机 OpenAI 形状的桩（固定文本），调度、预算、网关、存储与验收都是真实代码。
 * 这一格同时钉住两件事：批准前零步骤派发；批准后步骤状态/产物/预算来自服务端事实。
 */

const STUB_PORT = 4713;
const BACKEND_PORT = 4714;
const ANSWER = '雨夜资料要点：旧站台、未撑伞、来客在第七圈出现。';
const TITLE = '计划作者路径';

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
  // 作者显式开启一次控制 schema：全量浏览器里 UI 的 enable 按钮可能尚未完成能力读取，
  // 用同一产品端点做确定性 setup（GET 能力仍不迁移，产品路径不变）。
  const enabled = await backend.api.post(`/api/projects/${project}/agent/plans/enable`);
  expect(enabled.status()).toBe(200);
  mkdirSync(EVIDENCE, { recursive: true });
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-plan-authoring-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  // 固定端口 4713：必须等 stub 真正退出，否则下一次运行可能连着上一轮正在退出的
  // 进程（2026-11-03 整套复跑出现过一次：新 stub 绑不上端口，旧 stub 随即退出，
  // 第一次计划执行等到超时）。这里只改 teardown，不改断言、不加 retry。
  if (stub && stub.exitCode === null && stub.signalCode === null) {
    await new Promise<void>((resolve) => stub.once('exit', () => resolve()));
  }
  await backend?.stop();
});

async function openSession(page: Page, title: string): Promise<void> {
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  // 侧栏搜索是"先点开再输入"（UI-06/AC51 的定位教训）：不能直接找 searchbox。
  await page.getByRole('button', { name: '搜索对话' }).click();
  const search = page.getByRole('searchbox', { name: '搜索对话' });
  await expect(search).toBeVisible();
  await search.fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
}

async function createSession(title: string): Promise<string> {
  const created = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(created.status()).toBe(200);
  return (await created.json()).id as string;
}

test('slash 拟定 → 编辑版本 → 批准 → 真实执行、产物可读、刷新后仍在', async ({ page }) => {
  const title = `${TITLE}-${Date.now().toString(36)}`;
  const sessionId = await createSession(title);
  await openSession(page, title);

  // 项目第一次写计划前需要作者显式开启控制 schema（GET 能力不迁移）。
  const panel = page.getByTestId('plan-panel');
  const enable = panel.getByRole('button', { name: '启用执行计划' });
  if (await enable.isVisible().catch(() => false)) {
    await enable.click();
    await expect(panel.getByRole('button', { name: '＋ 拟定执行计划' })).toBeVisible();
  }

  // 入口：作者显式选择「拟定执行计划」，普通发送不会自动变成计划。
  await chooseComposerCommand(page, '拟定执行计划');
  const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('计划标题').fill('读资料 → 提纲');
  await dialog.getByLabel('计划目标').fill('先读选定资料，再给一份待审提纲。');
  await dialog.getByLabel('第 1 步标题').fill('读取选定资料');
  await dialog.getByLabel('第 1 步说明').fill('只读资料，用一句话复述关键事实。');
  await dialog.getByRole('button', { name: '再加一步' }).click();
  await dialog.getByLabel('第 2 步标题').fill('生成待审提纲');
  await dialog.getByLabel('第 2 步说明').fill('基于上一步结果，给三行待审提纲。');
  await dialog.getByLabel('第 2 步的依赖').selectOption({ index: 0 });
  await dialog.getByRole('button', { name: '提交候选' }).click();

  const card = page.getByRole('article', { name: '执行计划：读资料 → 提纲' });
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(card).toContainText('待你确认');
  await page.screenshot({ path: join(EVIDENCE, 'plan-reviewing-1600.png') });

  // 批准前：控制事实里没有任何 claimed 步骤，也没有产物。
  const listed = await backend.api.get(
    `/api/projects/${project}/agent/plans?session_id=${sessionId}`,
  );
  expect(listed.status()).toBe(200);
  const planId = (await listed.json()).plans[0].plan_id as string;
  const before = await backend.api.get(
    `/api/projects/${project}/agent/plans/${planId}/steps`,
  );
  expect(before.status()).toBe(200);
  const beforeSteps = (await before.json()).steps as Array<{ state: string; artifact_id: string }>;
  expect(beforeSteps.every((step) => step.state !== 'claimed' && !step.artifact_id)).toBe(true);

  // 受限编辑 → 服务端产生新 revision，旧批准不存在（必须重审）。
  await card.getByRole('button', { name: '编辑计划' }).click();
  const edit = page.getByRole('dialog', { name: '编辑执行计划' });
  await expect(edit).toBeVisible();
  await edit.getByLabel('第 1 步标题').fill('读取选定资料（修订）');
  await edit.getByRole('button', { name: '保存为新版本' }).click();

  // 还没批准过的候选没有可替代的旧版本：服务端拒绝旧候选、生成修订后的新候选。
  // 旧卡保留为"被拒绝"的历史事实，新卡是最新一条。
  const revisedCard = page.getByRole('article', { name: '执行计划：读资料 → 提纲' }).first();
  await expect(revisedCard).toContainText('读取选定资料（修订）');
  await expect(revisedCard).toContainText('待你确认');
  await expect(page.getByRole('article', { name: '执行计划：读资料 → 提纲' })).toHaveCount(2);
  await expect(page.getByRole('article', { name: '执行计划：读资料 → 提纲' }).last()).toContainText('拒绝');

  await revisedCard.getByRole('button', { name: '批准并执行此版本' }).click();

  // 修订后的候选是新的一条计划：后续进度按它的 id 读。
  const revisedList = await backend.api.get(
    `/api/projects/${project}/agent/plans?session_id=${sessionId}`,
  );
  const revisedPlanId = (await revisedList.json()).plans[0].plan_id as string;

  // 真实执行：两步都 accepted，计划 completed，产物与预算来自服务端。
  await expect
    .poll(
      async () => {
        const response = await backend.api.get(
          `/api/projects/${project}/agent/plans/${revisedPlanId}`,
        );
        return (await response.json()).plan.status as string;
      },
      { timeout: 120_000, intervals: [500, 1000, 2000] },
    )
    .toBe('completed');
  await expect(revisedCard).toContainText('已完成');
  await page.screenshot({ path: join(EVIDENCE, 'plan-completed-1600.png') });

  const steps = await backend.api.get(
    `/api/projects/${project}/agent/plans/${revisedPlanId}/steps`,
  );
  const stepRows = (await steps.json()).steps as Array<{
    state: string;
    artifact_id: string;
  }>;
  expect(stepRows.map((step) => step.state)).toEqual(['accepted', 'accepted']);
  expect(stepRows.every((step) => step.artifact_id)).toBe(true);

  // 作者能读到完整产物，而不是只有一个摘要。
  await revisedCard.getByRole('button', { name: '查看待审产物' }).first().click();
  await expect(revisedCard.locator('pre').first()).toContainText('旧站台');

  // 预算与批准绑定是服务端事实，不是界面估算。
  await revisedCard.getByText('预算与验收').click();
  await expect(revisedCard).toContainText('模型请求次数');
  await expect(revisedCard).toContainText('批准绑定');

  // 刷新后仍从会话时间线重开同一张卡（不是只活在内存里）。
  await page.reload();
  await openSession(page, title);
  await expect(
    page.getByRole('article', { name: '执行计划：读资料 → 提纲' }).first(),
  ).toContainText('已完成');
});

test('暂停与取消是真实控制事实；别的会话看不到这张计划', async ({ page }) => {
  const title = `${TITLE}-控制-${Date.now().toString(36)}`;
  const sessionId = await createSession(title);
  await openSession(page, title);

  const panel = page.getByTestId('plan-panel');
  await chooseComposerCommand(page, '拟定执行计划');
  await expect(panel).toBeVisible();
  // 新项目：读能力不迁移，作者显式开启一次（不批准、不执行任何计划）。
  const enable = panel.getByRole('button', { name: '启用执行计划' });
  if (await enable.isVisible().catch(() => false)) {
    await enable.click();
    await expect(panel.getByRole('button', { name: '＋ 拟定执行计划' })).toBeVisible();
  }
  const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  await dialog.getByLabel('计划标题').fill('控制路径');
  await dialog.getByLabel('计划目标').fill('检查暂停/取消。');
  await dialog.getByLabel('第 1 步标题').fill('读取资料');
  await dialog.getByLabel('第 1 步说明').fill('只读。');
  await dialog.getByRole('button', { name: '提交候选' }).click();

  const card = page.getByRole('article', { name: '执行计划：控制路径' });
  await expect(card).toBeVisible();
  const listed = await backend.api.get(
    `/api/projects/${project}/agent/plans?session_id=${sessionId}`,
  );
  const planId = (await listed.json()).plans[0].plan_id as string;

  const rejected = await backend.api.post(
    `/api/projects/${project}/agent/plans/${planId}/reject`,
    {
      data: {
        decision_id: 'reject-from-test',
        expected_control_version: (await listed.json()).plans[0].control_version,
        request_id: 'reject-from-test',
      },
    },
  );
  expect(rejected.status()).toBe(200);
  await expect(card).toContainText('拒绝');

  // 另一个会话的列表里没有这张卡。
  const other = await createSession(`${title}-other`);
  const otherList = await backend.api.get(
    `/api/projects/${project}/agent/plans?session_id=${other}`,
  );
  expect(otherList.status()).toBe(200);
  expect((await otherList.json()).plans).toEqual([]);
});


test('390px：拟定对话框与计划卡都不越过窄屏', async ({ page }) => {
  await backend.api.post(`/api/projects/${project}/agent/plans/enable`);
  const title = `${TITLE}-390-${Date.now().toString(36)}`;
  await createSession(title);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  const expand = page.getByRole('button', { name: '展开任务侧栏' });
  if (await expand.isVisible().catch(() => false)) await expand.click();
  await page.getByRole('button', { name: '搜索对话' }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();

  await page.getByRole('textbox', { name: '创作要求' }).fill('/');
  await page.getByRole('option').filter({ hasText: '拟定执行计划' }).first().click();
  const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  await expect(dialog).toBeVisible();
  await page.screenshot({ path: join(EVIDENCE, 'plan-dialog-390.png') });
  const dialogBox = (await dialog.boundingBox())!;
  expect(dialogBox.x).toBeGreaterThanOrEqual(0);
  expect(dialogBox.x + dialogBox.width).toBeLessThanOrEqual(391);

  await dialog.getByLabel('计划标题').fill('窄屏计划');
  await dialog.getByLabel('计划目标').fill('确认窄屏可编辑。');
  await dialog.getByLabel('第 1 步标题').fill('读资料');
  await dialog.getByLabel('第 1 步说明').fill('只读。');
  await dialog.getByRole('button', { name: '提交候选' }).click();
  const card = page.getByRole('article', { name: '执行计划：窄屏计划' });
  await expect(card).toBeVisible();
  const cardBox = (await card.boundingBox())!;
  expect(cardBox.x).toBeGreaterThanOrEqual(0);
  expect(cardBox.x + cardBox.width).toBeLessThanOrEqual(391);
});

test('让模型拟定候选：只填候选、不自动提交或执行', async ({ page }) => {
  const DRAFT_STUB_PORT = 4715;
  const DRAFT = JSON.stringify({
    title: '模型拟稿',
    goal: '先读选定资料，再给待审提纲。',
    steps: [
      { title: '读取选定资料', instruction: '只读资料，复述关键事实。' },
      { title: '生成待审提纲', instruction: '给三行提纲。', depends_on: [1] },
    ],
  });
  const stub = startStubProvider(repoRoot, DRAFT_STUB_PORT, DRAFT, 0);
  try {
    const deadline = Date.now() + 30_000;
    for (;;) {
      try {
        if ((await backend.api.get(`http://127.0.0.1:${DRAFT_STUB_PORT}/v1/models`)).ok()) break;
      } catch {
        // still starting
      }
      if (Date.now() > deadline) throw new Error('draft stub provider never answered');
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${DRAFT_STUB_PORT}/v1`,
        model: 'stub-writer',
        api_key: 'sk-plan-draft-canary',
        timeout_seconds: 30,
      },
    });
    expect(configured.status()).toBe(200);

    await backend.api.post(`/api/projects/${project}/agent/plans/enable`);
    const title = `${TITLE}-拟稿-${Date.now().toString(36)}`;
    const sessionId = await createSession(title);
    await openSession(page, title);

    await page.getByRole('textbox', { name: '创作要求' }).fill('/');
    await page.getByRole('option').filter({ hasText: '拟定执行计划' }).first().click();
    const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
    await dialog.getByLabel('计划目标').fill('先读选定资料，再给待审提纲。');
    await dialog.getByRole('button', { name: '让模型拟定' }).click();

    // 候选只填进对话框；批准/提交仍由作者决定。
    await expect(dialog.getByLabel('计划标题')).toHaveValue('模型拟稿', { timeout: 60_000 });
    await expect(dialog.getByLabel('第 1 步标题')).toHaveValue('读取选定资料');
    await expect(dialog.getByLabel('第 2 步标题')).toHaveValue('生成待审提纲');
    const listBefore = await backend.api.get(
      `/api/projects/${project}/agent/plans?session_id=${sessionId}`,
    );
    expect((await listBefore.json()).plans).toEqual([]);

    await dialog.getByRole('button', { name: '提交候选' }).click();
    const card = page.getByRole('article', { name: '执行计划：模型拟稿' });
    await expect(card).toBeVisible();
    await expect(card).toContainText('待你确认');
  } finally {
    stub.kill('SIGTERM');
  }
});

test('暂停后取消：控制事实可见，取消最终收敛为已取消', async ({ page }) => {
  const SLOW_STUB_PORT = 4717;
  const stub = startStubProvider(repoRoot, SLOW_STUB_PORT, '慢一点完成的资料。', 5);
  try {
    const deadline = Date.now() + 30_000;
    for (;;) {
      try {
        if ((await backend.api.get(`http://127.0.0.1:${SLOW_STUB_PORT}/v1/models`)).ok()) break;
      } catch {
        // still starting
      }
      if (Date.now() > deadline) throw new Error('slow stub provider never answered');
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${SLOW_STUB_PORT}/v1`,
        model: 'stub-writer',
        api_key: 'sk-plan-control-canary',
        timeout_seconds: 30,
      },
    });
    expect(configured.status()).toBe(200);
    await backend.api.post(`/api/projects/${project}/agent/plans/enable`);

    const title = `${TITLE}-控制-${Date.now().toString(36)}`;
    const sessionId = await createSession(title);
    await openSession(page, title);
    await page.getByRole('textbox', { name: '创作要求' }).fill('/');
    await page.getByRole('option').filter({ hasText: '拟定执行计划' }).first().click();
    const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
    await dialog.getByLabel('计划标题').fill('暂停取消路径');
    await dialog.getByLabel('计划目标').fill('检查暂停与取消。');
    await dialog.getByLabel('第 1 步标题').fill('慢速读资料');
    await dialog.getByLabel('第 1 步说明').fill('读得慢一点。');
    await expect(dialog.getByLabel('计划标题')).toHaveValue('暂停取消路径');
    await expect(dialog.getByLabel('第 1 步标题')).toHaveValue('慢速读资料');
    await expect(dialog.getByRole('button', { name: '提交候选' })).toBeEnabled({ timeout: 30_000 });
    await dialog.getByRole('button', { name: '提交候选' }).click();

    const card = page.getByRole('article', { name: '执行计划：暂停取消路径' });
    await expect(card).toBeVisible();
    await card.getByRole('button', { name: '批准并执行此版本' }).click();
    await expect(card).toContainText('执行中', { timeout: 30_000 });

    // 没有 4s 轮询（stream 正常时轮询被关掉）：这条必须在事件到达后很快出现，
    // 才能证明是 session 流通知驱动了重读，而不是定时器。
    await card.getByRole('button', { name: '暂停' }).click();
    // 先证明服务端确实把暂停投影进了 session 流，再看 UI 是否由它驱动。
    await expect
      .poll(
        async () => {
          const response = await backend.api.get(
            `/api/agent/sessions/${sessionId}?project_id=${project}`,
          );
          const events = (await response.json()).events as Array<{
            type: string;
            payload?: { event_type?: string };
          }>;
          return events.filter(
            (event) => event.type === 'plan_changed' && event.payload?.event_type === 'plan_paused',
          ).length;
        },
        { timeout: 5_000, intervals: [100, 200, 500] },
      )
      .toBeGreaterThan(0);
    await expect(card).toContainText('已暂停', { timeout: 5_000 });

    await card.getByRole('button', { name: '取消', exact: true }).click();
    await expect(card).toContainText('已取消', { timeout: 60_000 });
    // 取消是收敛后的终态，不是按钮点一下就假装没了。
    await expect(card.getByRole('button', { name: '批准并执行此版本' })).toHaveCount(0);
  } finally {
    stub.kill('SIGTERM');
  }
});

test('暂停 → 重新规划 → 拟定新版本：旧批准失效，需要重新审阅', async ({ page }) => {
  await backend.api.post(`/api/projects/${project}/agent/plans/enable`);
  const title = `${TITLE}-重规划-${Date.now().toString(36)}`;
  const sessionId = await createSession(title);

  const created = await backend.api.post(`/api/projects/${project}/agent/plans`, {
    data: {
      session_id: sessionId,
      title: '重规划路径',
      goal: '先暂停，再重规划。',
      steps: [
        { title: '读资料', instruction: '只读。' },
        { title: '给提纲', instruction: '给三行。' },
      ],
      request_id: `replan-create-${Date.now()}`,
    },
  });
  expect(created.status(), await created.text()).toBe(200);
  let plan = (await created.json()).plan as { plan_id: string; control_version: number };
  const reviewed = await backend.api.post(
    `/api/projects/${project}/agent/plans/${plan.plan_id}/review`,
    {
      data: { expected_control_version: plan.control_version, request_id: `replan-review-${Date.now()}` },
    },
  );
  expect(reviewed.status(), await reviewed.text()).toBe(200);
  plan = (await reviewed.json()).plan;
  const approved = await backend.api.post(
    `/api/projects/${project}/agent/plans/${plan.plan_id}/approve`,
    {
      data: {
        expected_control_version: plan.control_version,
        request_id: `replan-approve-${Date.now()}`,
        decision_id: `replan-approval-${Date.now()}`,
      },
    },
  );
  expect(approved.status(), await approved.text()).toBe(200);

  await openSession(page, title);
  const card = page.getByRole('article', { name: '执行计划：重规划路径' });
  await expect(card).toBeVisible();
  await expect(card).toContainText('已批准');

  await card.getByRole('button', { name: '暂停' }).click();
  await expect(card).toContainText('已暂停', { timeout: 5_000 });
  await card.getByRole('button', { name: '重新规划' }).click();
  await expect(card).toContainText('重规划中', { timeout: 5_000 });

  await card.getByRole('button', { name: '拟定新版本' }).click();
  const dialog = page.getByRole('dialog', { name: '编辑执行计划' });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('第 1 步标题').fill('读资料（修订）');
  const [revisionResponse] = await Promise.all([
    page.waitForResponse((response) => response.url().includes('/revision')),
    dialog.getByRole('button', { name: '保存为新版本' }).click(),
  ]);
  expect(revisionResponse.status(), await revisionResponse.text()).toBe(200);

  await expect(card).toContainText('第 2 版', { timeout: 10_000 });
  await expect(card).toContainText('待你确认');
  await expect(card.getByRole('button', { name: '批准并执行此版本' })).toBeVisible();
  // 旧批准没有被新版本继承。
  await card.getByText('预算与验收').click();
  await expect(card).toContainText('当前没有有效批准');
});


