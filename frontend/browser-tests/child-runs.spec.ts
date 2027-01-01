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

function childCalls(page: Page) {
  return page.getByTestId('child-runs').getByTestId('child-run');
}

function childInspector(page: Page) {
  return page.getByTestId('docked-child').getByTestId('child-run-inspector');
}

test('每次委派只显示一行调用，键盘或点击打开对应的右栏对话，刷新不重复', async ({ page }) => {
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

    await page.reload();
    await reopenSession(page, TITLE);
    const group = page.getByTestId('child-runs');
    const children = childCalls(page);
    const inspector = childInspector(page);
    await expect(children).toHaveCount(2, { timeout: 90_000 });
    await expect(group.getByRole('button')).toHaveCount(2);
    await expect(children.first()).toContainText(/调用.*已完成/);
    await expect(group).not.toContainText('核对第一条资料');
    await expect(group).not.toContainText(ANSWER);
    await expect(inspector).toBeHidden();

    // 直接打开右栏，一次回车即可查看第一项的结果与来源。
    await children.first().press('Enter');
    await expect(inspector.getByText('核对第一条资料', { exact: true })).toBeVisible();
    await expect(inspector.getByTestId('answer-body')).toHaveText(ANSWER);
    await inspector.getByText('来源与核查', { exact: true }).click();
    await expect(inspector.getByText(/引用来源/)).toBeVisible();
    await expect(inspector.getByText(/资料版本/)).toBeVisible();
    await expect(group).not.toContainText(ANSWER);
    await page.screenshot({ path: test.info().outputPath('child-calls-1600.png'), animations: 'disabled' });

    // 两个未命名的助手也要能直接切换，不能按名称选错任务。
    await children.last().click();
    await expect(inspector.getByText('核对第二条资料', { exact: true })).toBeVisible();
    await expect(inspector.getByText('核对第一条资料', { exact: true })).toHaveCount(0);

    // 再刷新一次，SSE 重放和重新读取都不会重复渲染。
    await page.reload();
    await reopenSession(page, TITLE);
    await expect(children).toHaveCount(2, { timeout: 90_000 });
    await expect(inspector).toBeHidden();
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

    const children = childCalls(page);
    await expect(children.filter({ hasText: '已完成' })).toHaveCount(1, { timeout: 120_000 });

    // 第二个孩子正在跑，从它的右栏对话单独取消。
    const running = children.filter({ hasText: /运行中|排队中/ });
    await expect(running).toBeVisible({ timeout: 120_000 });
    const task = page.getByTestId('sidebar-task-select').filter({ hasText: `${TITLE} 取消` });
    await expect(task).toContainText('正在执行');
    await expect(task).not.toContainText('等你的确认');
    await running.click();
    const inspector = childInspector(page);
    await expect(inspector.getByText('核对第二条资料', { exact: true })).toBeVisible();
    const cancelOne = inspector.getByRole('button', { name: '取消', exact: true });
    await expect(cancelOne).toBeVisible();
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
    const children = childCalls(page);
    await expect(children).toHaveCount(1, { timeout: 90_000 });
    await expect(children).toContainText('部分完成');
    await children.click();
    const inspector = childInspector(page);
    // 完成度与停止原因分开显示，失败不等于没有结论。
    await expect(inspector.getByTestId('child-run-completion')).toContainText('部分结论');
    await expect(inspector.getByTestId('child-run-completion')).toContainText('请求次数用完');
    await expect(inspector.getByTestId('child-run-budget')).toContainText('1/1 次请求');
    await expect(inspector.getByTestId('child-run-budget')).toHaveAttribute('title', /已用 1 \/ 获批 1 次请求/);
    await inspector.getByText('来源与核查', { exact: true }).click();
    await expect(inspector.getByTestId('child-run-unverified')).toContainText('协作助手已用最后一次请求整理结论，仍有内容待核对。');
    await expect(inspector).not.toContainText('冷却');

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
    await expect(children).toHaveCount(1, { timeout: 90_000 });
    await children.click();
    await expect(inspector.getByTestId('child-run-budget')).toContainText('1/1 次请求');
    await page.waitForTimeout(1500);
    expect(await childRequests()).toBe(first);
  } finally {
    stub.kill('SIGTERM');
  }
});

test('后台协作的徽标和执行过程在侧栏，主对话只提示自动继续', async ({ page }) => {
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

    const children = childCalls(page);
    await expect(children).toHaveCount(2, { timeout: 90_000 });
    await expect(page.getByTestId('child-runs')).not.toContainText('后台核对');
    await expect(page.getByTestId('child-runs').getByTestId('execution-process-group')).toHaveCount(0);

    // 本地模型桩只回正文。仅在此次打开对话时为真实记录补充思考与工具步骤。
    const thinking = '先比对守塔人的钥匙交接记录。';
    await page.route(/\/child-runs\/[^/]+\/transcript\?/, async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const tool = { tool_name: 'get_story_fact', call_id: 'read-key' };
      body.steps.splice(1, 0,
        { kind: 'thinking', summary: thinking },
        { ...tool, kind: 'tool_call', summary: JSON.stringify({ fact_id: factId }) },
        { ...tool, kind: 'tool_result', summary: '灯塔钥匙在门卫室', is_error: false },
      );
      await route.fulfill({ response, json: {
        ...body, thinking_count: 1, tool_call_count: 1,
        steps: body.steps.map((step: object, index: number) => ({ ...step, index })),
      } });
    });

    // 和主对话一样，执行过程在回答上方原位展开，切换时回答一直可见。
    await children.filter({ hasText: '时间线核查' }).click();
    const inspector = childInspector(page);
    await expect(inspector).toBeVisible({ timeout: 30_000 });
    await expect(inspector.getByText('后台', { exact: true })).toBeVisible();
    await expect(inspector.getByText('后台核对第一条资料', { exact: true })).toBeVisible();
    await expect(inspector.getByRole('tab')).toHaveCount(0);
    const turn = inspector.getByTestId('turn-transcript');
    const answer = turn.getByTestId('answer-body');
    const group = turn.getByTestId('execution-process-group');
    const disclosure = group.getByRole('button', { name: /执行过程/ });
    await expect(answer).toHaveText(ANSWER);
    await expect(disclosure).toHaveAttribute('aria-expanded', 'false');
    await expect(group.getByText(thinking)).toBeHidden();
    expect((await disclosure.boundingBox())!.y).toBeLessThan((await answer.boundingBox())!.y);
    await disclosure.click();
    await expect(group.getByText(thinking)).toBeVisible();
    await expect(group.getByRole('button', { name: /get_story_fact/ })).toBeVisible();
    await expect(answer).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('child-inline-process.png'), animations: 'disabled' });
    await disclosure.click();
    await expect(group.getByText(thinking)).toBeHidden();
    await expect(answer).toBeVisible();
    await inspector.getByRole('button', { name: '收起协作助手详情' }).click();
    await expect(inspector).toBeHidden();

    await children.filter({ hasText: '伏笔核查' }).click();
    await expect(inspector.getByText('后台', { exact: true })).toBeVisible();
    await expect(inspector.getByText('后台核对第二条资料', { exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(inspector).toBeHidden();

    const banner = page.getByTestId('subagent-wakeup-banner').first();
    await expect(banner).toContainText('主对话自动继续');
    await expect(banner.getByRole('button')).toHaveCount(0);
    await expect(page.getByTestId('subagent-wakeup-payload')).toHaveCount(0);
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

    const modelInput = section.getByLabel('协作助手的快速模型名称');
    await modelInput.fill('stub-fast-model');
    await section.getByRole('button', { name: '保存协作助手的快速模型设置' }).click();
    await expect(section.getByRole('status')).toContainText('已保存协作助手的快速模型设置。');

    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.getByRole('button', { name: '设置', exact: true }).click();
    await expect(page.getByTestId('fast-subagent-settings').getByLabel('协作助手的快速模型名称')).toHaveValue(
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
