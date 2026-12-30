import { expect, test, type Page } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

/**
 * 只读子任务面板的作者侧证据（SA04）：真实 HTTP + 真实桩 Provider 的一条完整委派链。
 *
 * 桩的计划是按请求索引的：第一笔父任务请求委派**两个**孩子，第二、三笔是孩子自己的请求
 * （材料已经在初始 prompt 里，直接作答），第四笔是父任务续跑后的汇总。延迟把「正在分析」
 * 那一格按住，单孩子取消才有一个真实窗口。
 *
 * 这里证的是界面事件、可读文案、刷新去重与单孩子取消；正典写入、审批与 SSE 协议另有专门的门。
 */

const STUB_PORT = 4657;
const BACKEND_PORT = 4687;
const ANSWER = '子任务结论：灯塔钥匙在门卫室。';
const TITLE = '只读子任务面板';

const repoRoot = join(process.cwd(), '..');
let backend: IsolatedBackend;
let scoped = '';
let factId = '';

test.use({ actionTimeout: 20_000, viewport: { width: 1600, height: 900 } });

async function seedFact(): Promise<string> {
  const entity = await backend.api.post(`/api/story/entities?project_id=${scoped}`, {
    data: { kind: 'character', name: '林默', summary: '守塔人' },
  });
  expect(entity.status()).toBe(200);
  const entityId = ((await entity.json()) as { id: string }).id;
  const fact = await backend.api.post(`/api/story/facts?project_id=${scoped}`, {
    data: {
      subject_entity_id: entityId,
      predicate: 'keeps',
      object_value: '灯塔钥匙在门卫室',
      status: 'active',
    },
  });
  expect(fact.status()).toBe(200);
  return ((await fact.json()) as { id: string }).id;
}

test.beforeAll(async () => {
  // 起一个自己的后端 + 桩（两个进程各要一会儿）：这条 hook 的默认 30s 不够。
  test.setTimeout(180_000);
  backend = await startIsolatedBackend(BACKEND_PORT);
  scoped = (await (await backend.api.get('/api/config')).json()).story.projectId;
  factId = await seedFact();
});

/**
 * 每一例起**自己的**桩：桩的工具计划是按请求序号消费的，两例共用会互相吃计划
 * （第二例拿到的全是「回正文」，于是根本没有委派）。
 */
async function startStubFor(port: number, plan: unknown[], delaySeconds: number): Promise<ChildProcess> {
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-child-plan-'));
  const planFile = join(planDir, 'plan.json');
  writeFileSync(planFile, JSON.stringify(plan), 'utf-8');
  const started = startStubProvider(repoRoot, port, ANSWER, delaySeconds, planFile);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${port}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`stub provider never answered on ${port}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${port}/v1`,
      model: 'stub-writer',
      api_key: 'sk-child-runs-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
  return started;
}

function delegateCall(id: string, instruction: string): Record<string, unknown> {
  return {
    id,
    function: {
      name: 'delegate_readonly_analysis',
      arguments: {
        instruction,
        material_refs: [factId],
        tools: ['get_story_fact'],
        budget: 2,
      },
    },
  };
}

test.afterAll(async () => {
  await backend?.stop();
});

let sessionId = '';

async function openSession(page: Page, title: string) {
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, { data: { title } });
  expect(created.status()).toBe(200);
  sessionId = ((await created.json()) as { id: string }).id;
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话', exact: true }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
}

async function reopenSession(page: Page, title: string) {
  // 刷新后 URL 不带 session id（产品既有行为）：像作者一样从侧边栏再选一次。
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '搜索对话', exact: true }).click();
  await page.getByRole('searchbox', { name: '搜索对话' }).fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
}

function expandChildren(page: Page) {
  // 只取面板自己的那颗折叠按钮：侧边栏的会话行也可能带相同的标题文字。
  return page.getByTestId('child-runs').getByRole('button', { name: /子代理任务/ });
}

test('只读子任务在时间线上有可读状态、结果与来源，刷新不重复', async ({ page }) => {
  test.setTimeout(240_000);
  // **同一个模型动作批次**里派两个孩子（SA-AC08）：第一笔请求同时回两个委派调用，
  // 之后两笔分别是两个孩子自己的请求，最后一笔是父任务拿到两份结果后的汇总。
  const stub = await startStubFor(STUB_PORT, [
    [delegateCall('delegate-1', '核对第一条资料'), delegateCall('delegate-2', '核对第二条资料')],
    // 桩的约定：`null` 表示这一笔回正文；`[]` 是「回了工具调用但清单为空」。
    null,
    null,
    null,
  ], 0);
  try {
    await openSession(page, TITLE);

  await page.getByLabel('创作要求').fill('看看资料有没有矛盾');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  // 等这一回合在服务端收尾（父任务 + 两个孩子）。
  await expect
    .poll(
      async () => {
        const body = (await (await backend.api.get(`/api/agent/sessions/${sessionId}?project_id=${scoped}`)).json()) as any;
        const turn = (body.turns ?? []).at(-1) ?? {};
        return `${turn.status}:${(turn.child_runs ?? []).length}`;
      },
      { timeout: 180_000, intervals: [1000] },
    )
    .toBe('succeeded:2');

  // 刷新之后重新打开同一个会话：面板与孩子明细都来自服务端事实。
  await page.reload();
  await reopenSession(page, TITLE);
  const toggle = expandChildren(page);
  await expect(toggle).toBeVisible({ timeout: 90_000 });
  await expect(toggle).toContainText('2 个');

  // 键盘可用：聚焦之后回车能展开（不依赖鼠标）。
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');

  const children = page.getByTestId('child-run');
  await expect(children).toHaveCount(2);
  await expect(children.first()).toContainText('核对第一条资料');
  await expect(children.first()).toContainText('已完成');
  await expect(children.first()).toContainText('子任务结论：灯塔钥匙在门卫室。');
  await expect(children.first()).toContainText('来源：');
  await expect(children.first()).toContainText('版本：');

  // 再刷新一次：SSE 重放/重新读取之后不重复渲染同一个孩子。
  await page.reload();
  await reopenSession(page, TITLE);
  const reopened = page.getByTestId('child-runs').getByRole('button', { name: /子代理任务/ });
  await expect(reopened).toBeVisible({ timeout: 90_000 });
  await reopened.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('child-run')).toHaveCount(2);
  } finally {
    stub.kill('SIGTERM');
  }
});

test('每个孩子可以单独取消，另一个照常跑完，父任务收尾', async ({ page }) => {
  test.setTimeout(240_000);
  // 第一个孩子很快跑完；第二个孩子被 `--delay` 按住，取消才有真实窗口。
  const stub = await startStubFor(STUB_PORT + 1, [
    [delegateCall('delegate-1', '核对第一条资料')],
    null,
    [delegateCall('delegate-2', '核对第二条资料')],
    null,
    null,
  ], 4);
  try {
    await openSession(page, `${TITLE} 取消`);

    await page.getByLabel('创作要求').fill('看看资料有没有矛盾');
    await page.getByRole('button', { name: '发送', exact: true }).click();

    // 面板默认是折叠的：先等它出现并展开，再读孩子明细。
    const toggle = expandChildren(page);
    await expect(toggle).toBeVisible({ timeout: 120_000 });
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click();

    // 第一个孩子跑完（面板从服务端事实刷新出来）。
    const children = page.getByTestId('child-run');
    await expect(children.filter({ hasText: '已完成' })).toHaveCount(1, { timeout: 120_000 });

    // 第二个孩子正在跑：单独取消它。
    const cancelOne = page.getByRole('button', { name: /取消这一个子代理任务/ }).last();
    await expect(cancelOne).toBeVisible({ timeout: 120_000 });
    const cancelResponse = page.waitForResponse(
      (res) => /\/child-runs\/[^/]+\/cancel$/.test(new URL(res.url()).pathname),
      { timeout: 60_000 },
    );
    // 取消之前先记下被取消那个孩子在桩侧已经发出的请求数（P1-a：取消之后不许再发）。
    const stubRequests = async (): Promise<any[]> => {
      const body = (await (
        await backend.api.get(`http://127.0.0.1:${STUB_PORT + 1}/v1/__test__/requests`)
      ).json()) as any;
      return (body?.requests ?? []) as any[];
    };
    // 只数**孩子自己的**请求：孩子的系统提示与父任务不同，父任务续跑里也会出现这条指令。
    const childRequests = (items: any[]): number =>
      items.filter((item) => {
        const text = JSON.stringify(item?.body ?? item);
        return text.includes('只读分析子任务') && text.includes('核对第二条资料');
      }).length;
    const beforeCancel = childRequests(await stubRequests());

    await cancelOne.click();
    const response = await cancelResponse;
    expect(response.status()).toBe(200);
    // 取消落地之后不再有新请求；等一拍再数，读数必须与取消前一致。
    await page.waitForTimeout(2000);
    const afterCancel = childRequests(await stubRequests());
    expect(afterCancel).toBe(beforeCancel);

    // 只取消这一个：另一个的「已完成」保持不变，父任务收尾（不再停在等待）。
    await expect(children.filter({ hasText: '已取消' })).toHaveCount(1, { timeout: 60_000 });
    await expect(children.filter({ hasText: '已完成' })).toHaveCount(1, { timeout: 60_000 });
    await expect
      .poll(
        async () => {
          const body = (await (await backend.api.get(`/api/agent/sessions/${sessionId}?project_id=${scoped}`)).json()) as any;
          const turn = (body.turns ?? []).at(-1) ?? {};
          return `${turn.status}:${(turn.child_runs ?? []).map((item: any) => item.status).sort().join(',')}`;
        },
        { timeout: 180_000, intervals: [1000] },
      )
      .toBe('succeeded:cancelled,succeeded');
  } finally {
    stub.kill('SIGTERM');
  }
});


test('额度用尽的子任务在界面上显示部分结论与缺项，刷新不重跑', async ({ page }) => {
  test.setTimeout(240_000);
  // RB04（AC23）：这一例的委派只获批 **1** 次请求 —— 那一次就是收尾请求。孩子只能交出
  // 没有指名来源的正文，宿主按结构校验降级成 `partial`，并把缺项写进 `unverified`。
  // 界面要把「部分结论 + 缺项 + 已用/获批」都显示出来，而且刷新之后不许重跑（计数不变）。
  const budgetOne = delegateCall('delegate-1', '核对第一条资料');
  (budgetOne.function as { arguments: Record<string, unknown> }).arguments.budget = 1;
  const stub = await startStubFor(STUB_PORT + 2, [[budgetOne], null, null], 0);
  try {
    await openSession(page, `${TITLE} 部分结论`);

    await page.getByLabel('创作要求').fill('看看资料有没有矛盾');
    await page.getByRole('button', { name: '发送', exact: true }).click();

    await expect
      .poll(
        async () => {
          const body = (await (await backend.api.get(`/api/agent/sessions/${sessionId}?project_id=${scoped}`)).json()) as any;
          const turn = (body.turns ?? []).at(-1) ?? {};
          const child = (turn.child_runs ?? [])[0] ?? {};
          return `${turn.status}:${child.status}:${child.completion}:${child.budget?.charged}`;
        },
        { timeout: 180_000, intervals: [1000] },
      )
      .toBe('succeeded:failed:partial:1');

    await page.reload();
    await reopenSession(page, `${TITLE} 部分结论`);
    const toggle = expandChildren(page);
    await expect(toggle).toBeVisible({ timeout: 90_000 });
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click();

    const children = page.getByTestId('child-run');
    await expect(children).toHaveCount(1);
    // 完成度与停止原因分开显示：失败不等于没有结论，也不许被说成服务商冷却。
    await expect(children.first().getByTestId('child-run-completion')).toContainText('部分结论');
    await expect(children.first().getByTestId('child-run-completion')).toContainText('请求次数用完');
    await expect(children.first().getByTestId('child-run-budget')).toContainText('1/1 步');
    await expect(children.first().getByTestId('child-run-budget')).toHaveAttribute('title', /已用 1 \/ 获批 1 次请求/);
    await expect(children.first().getByTestId('child-run-unverified')).toContainText('收尾');
    await expect(children.first()).not.toContainText('冷却');

    // 刷新之后不重跑：桩侧孩子自己的请求数不变，账本里的已用也还是 1。
    const childRequests = async (): Promise<number> => {
      const body = (await (
        await backend.api.get(`http://127.0.0.1:${STUB_PORT + 2}/v1/__test__/requests`)
      ).json()) as any;
      return ((body?.requests ?? []) as any[]).filter((item) =>
        JSON.stringify(item?.body ?? item).includes('只读分析子任务'),
      ).length;
    };
    const first = await childRequests();
    await page.reload();
    await reopenSession(page, `${TITLE} 部分结论`);
    // 面板刷新后回到折叠态（产品既有行为）：先展开再数明细。
    const again = expandChildren(page);
    await expect(again).toBeVisible({ timeout: 90_000 });
    if ((await again.getAttribute('aria-expanded')) !== 'true') await again.click();
    await expect(page.getByTestId('child-run')).toHaveCount(1, { timeout: 90_000 });
    await page.waitForTimeout(1500);
    expect(await childRequests()).toBe(first);
  } finally {
    stub.kill('SIGTERM');
  }
});

test('后台子代理显示后台徽标、可展开执行过程，并渲染自动唤醒横幅', async ({ page }) => {
  test.setTimeout(240_000);
  const bgCall = (id: string, instruction: string, role: string): Record<string, unknown> => ({
    id,
    function: {
      name: 'delegate_readonly_analysis',
      arguments: {
        instruction,
        role,
        material_refs: [factId],
        tools: ['get_story_fact'],
        budget: 2,
        wait: false,
      },
    },
  });
  const stub = await startStubFor(
    STUB_PORT + 3,
    [
      [
        bgCall('delegate-bg-1', '后台核对第一条资料', '时间线核查'),
        bgCall('delegate-bg-2', '后台核对第二条资料', '伏笔核查'),
      ],
      null,
      null,
      null,
      null,
    ],
    0,
  );
  try {
    await openSession(page, `${TITLE} 后台唤醒`);

    await page.getByLabel('创作要求').fill('请后台核查这两条资料');
    await page.getByRole('button', { name: '发送', exact: true }).click();

    await expect
      .poll(
        async () => {
          const body = (await (await backend.api.get(`/api/agent/sessions/${sessionId}?project_id=${scoped}`)).json()) as any;
          const turns = (body.turns ?? []) as any[];
          const parentTurn = turns.find((item) => (item.child_runs ?? []).length > 0);
          if (!parentTurn) return 'waiting-parent';
          const children = (parentTurn.child_runs ?? []) as any[];
          const allBgDone = children.length === 2
            && children.every((item) => item.execution_mode === 'background' && item.status === 'succeeded');
          const wakeDone = turns.some(
            (item) => item.context?.trigger === 'subagent_wakeup' && item.status === 'succeeded',
          );
          return `${parentTurn.status}:${allBgDone}:${wakeDone}`;
        },
        { timeout: 180_000, intervals: [1000] },
      )
      .toBe('succeeded:true:true');

    await page.reload();
    await reopenSession(page, `${TITLE} 后台唤醒`);

    const toggle = expandChildren(page);
    await expect(toggle).toBeVisible({ timeout: 90_000 });
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click();

    await expect(page.getByTestId('child-run-background')).toHaveCount(2);

    // 懒加载执行过程抽屉，并在收起后隐藏明细。
    const transcriptToggle = page.getByTestId('child-run').first().getByTestId('child-run-transcript-toggle');
    await expect(transcriptToggle).toHaveText('查看过程');
    await transcriptToggle.click();
    const transcript = page.getByTestId('child-run').first().getByTestId('child-run-transcript');
    await expect(transcript).toBeVisible({ timeout: 30_000 });
    await expect(transcript).toContainText('任务');
    await expect(transcriptToggle).toHaveText('收起过程');
    await transcriptToggle.click();
    await expect(transcript).toBeHidden();

    // 点击「推理与详情」在右侧打开子代理检查栏，验证推理过程与结论标签页切换。
    await page.getByTestId('child-run').first().getByTestId('child-run-inspect-button').click();
    const inspector = page.getByTestId('child-run-inspector');
    await expect(inspector).toBeVisible({ timeout: 30_000 });
    await expect(inspector.getByTestId('child-inspector-tab-trace')).toHaveAttribute('aria-selected', 'true');
    await inspector.getByTestId('child-inspector-tab-result').click();
    await expect(inspector.getByTestId('child-inspector-tab-result')).toHaveAttribute('aria-selected', 'true');
    await inspector.getByRole('button', { name: '收起子代理详情' }).click();
    await expect(inspector).toBeHidden();

    // 自动唤醒横幅默认折叠载荷，展开与收起都工作正常。
    const banner = page.getByTestId('subagent-wakeup-banner').first();
    await expect(banner).toBeVisible({ timeout: 30_000 });
    await expect(banner).toContainText('子代理回报自动唤醒');
    const detailToggle = banner.getByRole('button', { name: '查看详情' });
    await detailToggle.click();
    await expect(page.getByTestId('subagent-wakeup-payload')).toBeVisible();
    await banner.getByRole('button', { name: '收起详情' }).click();
    await expect(page.getByTestId('subagent-wakeup-payload')).toBeHidden();
  } finally {
    stub.kill('SIGTERM');
  }
});

test('设置面板可保存快速子代理模型配置并在刷新后保留', async ({ page }) => {
  test.setTimeout(120_000);
  try {
    await page.goto(`${backend.origin}/`);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '设置', exact: true }).click();

    const section = page.getByTestId('fast-subagent-settings');
    await expect(section).toBeVisible({ timeout: 30_000 });

    const modelInput = section.getByLabel('快速子代理模型名称');
    await modelInput.fill('stub-fast-model');
    await section.getByRole('button', { name: '保存快速子代理设置' }).click();
    await expect(section.getByRole('status')).toContainText('已保存快速子代理设置。');

    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '设置', exact: true }).click();
    await expect(page.getByTestId('fast-subagent-settings').getByLabel('快速子代理模型名称')).toHaveValue(
      'stub-fast-model',
    );
  } finally {
    await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
      data: {
        subagent_fast_provider: '',
        subagent_fast_model: '',
      },
    });
  }
});
