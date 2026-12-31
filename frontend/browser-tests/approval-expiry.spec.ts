import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { existsSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, sep } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

/**
 * 审批过期（TTL）那一格第一次在屏幕上被测（#45）。
 *
 * 为什么值得单独测：过期的后果是**作者按下去的那一笔不算数了**，这是「作者控制」的一半；
 * 另一半是「作者没批准的那一笔不许落库」。服务层早有 `tests/test_agent_interaction_expiry.py`
 * 守着 `expire_due_interactions` 与 `AgentExpired`，但屏幕上从来没有一条用例证明：
 * 卡片挂到过期之后，作者看见的是**一个说得出原因的显式状态**，而不是继续停在「等待批准」。
 * §40/§41 那两条坏按钮就是这个形状 —— 只在跨线时才现形，所以这一格也必须跨线。
 *
 * 产品默认 TTL 是 1800 s 且**明确不可配置**（0.4.0 契约文档：「不可由调用方或界面配置」），
 * 所以这里不给产品开一个只为测试用的后门，而是**把夹具里那颗一次性时钟拨过去**：
 * 隔离后端用的是 `mkdtemp` 的临时 vault，本用例把那张 pending 交互行的 `expires_at` 改成过去，
 * 然后让服务端**走它自己的收口路径**（读时间线时清扫、批准时判据）。改的是夹具的时钟，
 * 不是产品的行为；`data/.storyide/` 不在射程内（`forceExpireThePendingCard` 里那两道路径断言
 * 就是拦这个的 —— 这个函数会写库，而 Python 侧的 vaultguard 管不到浏览器套件）。
 *
 * 这一格守着 §46 量出来的两个缺陷（都在 0.6.0 这条路上，旧树没有）：
 * ① 过期行**跨 attempt 污染批次**：上一个 attempt 留下的 `expired` 行把这一 attempt 的合法批准否掉 ——
 *    决定落了库、HTTP 却回 410、恢复 attempt 也不建，作者面对一张按不动的卡。当时实测到点击那一刻
 *    服务端状态是对的（`waiting_user` + 一枚新鲜的 `call_mem_b`，version 1），而同一份最小载荷打在
 *    没有过期兄弟行的新鲜卡上拿到 200。修法：批次算账收进「这一次 attempt」的范围。
 * ② 挂起占位被当成已回答：重试那一跑的历史里带着「等待作者回答后继续。」，于是可以不问作者、
 *    也不执行那一笔，直接把回合报成 succeeded。修法见 `store.create_retry_attempt` 里那句改写；
 *    本用例守的是它的另一半 —— 重试之后**必须再要作者批一次**，批了才只执行一次。
 */

const STUB_PORT = 4655;
const BACKEND_PORT = 4703;
const TITLE = '审批过期这一格';
const CONTENT = '作者喜欢短句-过期面';
const ANSWER = '好的，记下了。';
const PAST = '2020-01-01T00:00:00+00:00';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let scoped = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  const planFile = join(tmpdir(), `expiry-tool-plan-${process.pid}.json`);
  writeFileSync(
    planFile,
    JSON.stringify([
      [{ id: 'call_mem_a', function: { name: 'propose_agent_memory', arguments: { kind: 'workflow', content: CONTENT, layer: 'project' } } }],
      [{ id: 'call_mem_b', function: { name: 'propose_agent_memory', arguments: { kind: 'workflow', content: CONTENT, layer: 'project' } } }],
    ]),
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
    await new Promise((wait) => setTimeout(wait, 200));
  }
  scoped = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-expiry-canary',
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

async function turnFace(sessionId: string): Promise<{ id: string; status: string; error_code: string | null }> {
  const detail = (await (await backend.api.get(`/api/agent/sessions/${sessionId}?project_id=${scoped}`)).json()) as {
    turns: { id: string; status: string; error_code: string | null }[];
  };
  const turn = detail.turns?.[0];
  expect(turn, '时间线里没有那一回合').toBeTruthy();
  return { id: turn.id, status: turn.status, error_code: turn.error_code };
}

/** 把那张还在等待的交互行的到期时间拨到过去；改不到恰好一行就是前提没造出来。 */
function forceExpireThePendingCard(): void {
  const dbFile = join(backend.vault, '.storyide', 'agent.sqlite3');
  expect(existsSync(dbFile), `隔离后端的库不在 ${dbFile}`).toBe(true);
  expect(resolve(dbFile).startsWith(resolve(backend.vault) + sep), '要改的库不在隔离 vault 里面').toBe(true);
  expect(dbFile.includes(join('data', '.storyide')), '改到了真 vault 的形状').toBe(false);
  const db = new DatabaseSync(dbFile);
  try {
    // 后端可能还在写审批事件。与 agent 库的连接策略一致，等它释放写锁。
    db.exec('PRAGMA busy_timeout = 5000');
    const changed = db
      .prepare("UPDATE agent_v2_interactions SET expires_at = ? WHERE status = 'pending'")
      .run(PAST);
    expect(Number(changed.changes), '没有正好一张等待中的审批卡可以拨过期').toBe(1);
  } finally {
    db.close();
  }
}

test('审批卡挂到过期：屏幕上收成一个说得出原因的显式状态，且什么都没落库', async ({ page }) => {
  test.setTimeout(240_000);
  const created = await backend.api.post(`/api/agent/sessions?project_id=${scoped}`, {
    // 新会话默认已是 auto（DEV-20261011-001）；过期这条路显式用 ask。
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

  await page.getByLabel('创作要求').fill('记一条记忆');
  await page.getByRole('button', { name: '发送', exact: true }).click();

  const waiting = page.locator('[data-outcome="waiting"]');
  await expect(waiting, '回合没有停在等待作者批准').toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId('interaction-detail')).toContainText('propose_agent_memory');
  const faceWithCard = (await (await backend.api.get(`/api/agent/sessions/${session.id}?project_id=${scoped}`)).json()) as {
    turns: { pending_interaction?: { items?: { interaction_id: string; version: number }[] } }[];
  };
  const cardItem = faceWithCard.turns?.[0]?.pending_interaction?.items?.[0];
  expect(cardItem, '时间线里读不到那张等待中的卡').toBeTruthy();
  const card = { interaction_id: String(cardItem!.interaction_id), version: Number(cardItem!.version) };
  expect(await candidateCount(), '还没批准就落了候选').toBe(0);

  // 作者迟迟没回来：拨一下那颗时钟，剩下的交给服务端自己收口。
  forceExpireThePendingCard();
  await expect
    .poll(async () => (await turnFace(session.id)).status, {
      timeout: 30_000,
      message: '过期的卡在服务端时间线上没有收口',
    })
    .toBe('expired');
  const face = await turnFace(session.id);
  expect(face.error_code).toBe('interaction_expired');

  // 屏幕上：等待中的那一行消失，并且作者看得见「为什么」。
  await expect(page.locator('[data-outcome="waiting"]'), '过期之后界面还停在「等待批准」').toHaveCount(0, {
    timeout: 30_000,
  });
  await expect(page.locator('[data-outcome]').first(), '过期这一格在界面上说不出原因').toContainText('过期');

  // 拿那张已经过期的卡硬按批准：必须是 410 + 说得出是哪一格（不是 200，也不是 §40 那种 400），
  // 而且被拒不许顺手把那笔写落下来。载荷就是界面上那一按的形状：只有 approved / decision。
  // 两条错法各有各的拒法，都实测过、都写死在这里：
  // ① 像界面那样只发 approved / decision —— 回合已经不在等待，服务端说不等了（400）；
  // ② 指名那枚已经过期的交互行 —— 服务端说它过期了（410，与 `AgentExpired` 的映射一致）。
  const minimal = await backend.api.post(
    `/api/agent/sessions/${session.id}/turns/${face.id}/interaction?project_id=${scoped}`,
    { data: { approved: true, decision: 'approve' } },
  );
  const minimalBody = await minimal.text();
  expect(minimal.status(), `过期之后按界面那种载荷批准拿到了 ${minimal.status()}`).toBe(400);
  expect(JSON.parse(minimalBody).detail).toBe('agent turn is not waiting for user input');

  const named = await backend.api.post(
    `/api/agent/sessions/${session.id}/turns/${face.id}/interaction?project_id=${scoped}`,
    { data: { approved: true, decision: 'approve', interaction_id: card.interaction_id, version: card.version } },
  );
  const namedBody = await named.text();
  expect(named.status(), `指名过期那一行去批准拿到了 ${named.status()}`).toBe(410);
  expect(JSON.parse(namedBody).detail).toBe('agent interaction expired');
  expect(await candidateCount(), '过期之后的硬批准把那一笔写落库了').toBe(0);

  // 过期收口之后，durable 记录里那一笔工具的终态一次都没有出现过 ——
  // 「作者没批过的东西不许执行」在这一格的可查证据。
  const events = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0&project_id=${scoped}`)).json()) as {
    events: { type: string }[];
  };
  const kinds = events.events.map((event) => event.type);
  expect(kinds.filter((kind) => kind === 'tool_finished').length, '过期没收到的批准却执行了工具').toBe(0);
  expect(kinds.filter((kind) => kind === 'approval_required').length).toBe(1);

  // 作者的补救路径必须真的走得通（§46 缺陷 ① 修好之后补回来的一节）：
  // 重试 → 系统重新要作者批一次（不许拿那张已经死掉的卡当授权）→ 按「批准」拿到 200 →
  // 那一笔**执行且只执行一次**。这一节在缺陷还在的时候是红的：按下去拿 410、回合停在 expired。
  await page.getByRole('button', { name: '重试', exact: true }).click();
  const reasked = page.locator('[data-outcome="waiting"]').first();
  await expect(reasked, '重试之后没有再要作者批准').toBeVisible({ timeout: 60_000 });
  expect(await candidateCount(), '重试自己就把那一笔写落库了').toBe(0);

  const approvalResponse = page
    .waitForResponse((res) => /\/interaction$/.test(new URL(res.url()).pathname), { timeout: 20_000 })
    .catch(() => null);
  await page.getByTestId('interaction-detail').getByRole('button', { name: '批准', exact: true }).click();
  const approved = await approvalResponse;
  expect(approved?.status(), `重新批准拿到了 ${approved?.status()}`).toBe(200);

  await expect(page.locator('[data-outcome="succeeded"]').first(), '重新批准之后回合没有续跑完成').toBeVisible({
    timeout: 60_000,
  });
  await expect.poll(async () => await candidateCount(), '重新批准之后那条记忆没落成候选').toBe(1);
  const after = (await (await backend.api.get(`/api/agent/sessions/${session.id}/events?after=0&project_id=${scoped}`)).json()) as {
    events: { type: string }[];
  };
  const afterKinds = after.events.map((event) => event.type);
  expect(afterKinds.filter((kind) => kind === 'approval_required').length, '同一笔操作要了作者两次批准').toBe(2);
  expect(afterKinds.filter((kind) => kind === 'tool_finished').length, '批准过的那一笔执行了不止一次').toBe(1);
});
