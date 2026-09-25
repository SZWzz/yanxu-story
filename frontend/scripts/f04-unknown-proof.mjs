/**
 * F04 第 2 片的**真后端**证据：一次真崩溃造出 unknown 回合，然后在真浏览器里走那两个新端点。
 *
 * 为什么要有这个脚本而不是加一条 Playwright 规格：unknown 只能由「持有 lease 的 worker 死了、
 * 新进程重启时去回收」产生（`agent_service.py#_store` 里的 `recover_incomplete_turns` →
 * `run_unknown` / `service_restarted`）。浏览器门的 webServer 是所有规格共用的一台，为了造这一格
 * 把它打死再等 lease，会把整门其余规格一起拖下水；所以这一格按仓里的老规矩做一次性量具，
 * 产出提交用的 JSON 读数，不进 CI。
 *
 * 读数以**口径**分档，不把没量到的算成量到了：
 *  ─ A 档（确定性）：`run_bash` 睡 20 秒，那一笔必然停在 running → 回收后 outcome_unknown。
 *    它是**不可对账**的工具，所以量的是「列表 + 判定门 + 服务端真实 409」。
 *  ─ B 档（尽力而为）：批准后抢 `write_file` 的执行窗口。operation 是批准之后执行时才建的
 *    （毫秒级窗口），抢到才有可对账那一格；抢不到就在读数里写 miss，不拿 A 档冒充 B 档。
 *
 *   STORYIDE_PYTHON='<解释器>' node frontend/scripts/f04-unknown-proof.mjs
 */
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  REPO_ROOT,
  bootBackend,
  launchBrowser,
  openWorkspace,
  requireInterpreter,
  startStubProvider,
  waitStubReady,
} from './f01-capture-lib.mjs';

const OUT = process.env.F04_OUT?.trim() || join(REPO_ROOT, 'docs/implementation/f04-unknown-proof');
mkdirSync(OUT, { recursive: true });
const python = requireInterpreter();
const PORT = 4196;
const STUB_PORT = 4197;
const LEASE_WAIT_MS = 80_000;

const backend = await bootBackend({ python, port: PORT, prefix: 'f04-unk' });
const { api, projectId, origin } = backend;
let stamp = Date.now();
const rid = (tag) => `${tag}-${(stamp += 1)}`;

const q = `project_id=${encodeURIComponent(projectId)}`;

async function newSession(title, mode) {
  const res = await api.post(`/api/agent/sessions?${q}`, {
    data: { title, authorization_mode: mode },
  });
  if (!res.ok()) throw new Error(`建任务失败 ${res.status()} ${await res.text()}`);
  return (await res.json()).id;
}

async function send(sessionId, content) {
  const res = await api.post(`/api/agent/sessions/${sessionId}/messages?${q}`, {
    data: { request_id: rid('msg'), content },
  });
  if (!(res.status() === 202 || res.ok())) throw new Error(`发消息失败 ${res.status()} ${await res.text()}`);
  return (await res.json()).turn?.id ?? null;
}

async function ops(sessionId, turnId) {
  const res = await api.get(`/api/agent/sessions/${sessionId}/turns/${turnId}/operations?${q}`);
  if (!res.ok()) return { httpStatus: res.status(), operations: [] };
  return { httpStatus: res.status(), operations: (await res.json()).operations ?? [] };
}

async function pointAtStub(port) {
  const res = await api.put(`/api/story/model-settings?${q}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${port}/v1`,
      model: 'stub-writer',
      api_key: 'sk-f04-local-only',
      timeout_seconds: 30,
    },
  });
  if (!res.ok()) throw new Error(`接线失败 ${res.status()} ${await res.text()}`);
}

async function pickTask(page, title) {
  const row = page.getByRole('button', { name: new RegExp(title.slice(0, 8)) }).first();
  try {
    await row.waitFor({ state: 'visible', timeout: 10_000 });
  } catch {
    return false;
  }
  await row.click({ force: true });
  await page.waitForTimeout(900);
  return true;
}

function writePlan(name, rounds) {
  const dir = mkdtempSync(join(tmpdir(), 'storyide-f04-plan-'));
  const file = join(dir, name);
  writeFileSync(file, JSON.stringify(rounds), 'utf8');
  return file;
}

/** 轮询到某一笔 operation 进入给定状态就返回它；到期返回 null。 */
async function waitForOperation(sessionId, turnId, statuses, timeoutMs) {
  const until = Date.now() + timeoutMs;
  let last = { httpStatus: 0, operations: [] };
  while (Date.now() < until) {
    last = await ops(sessionId, turnId);
    const hit = last.operations.find((row) => statuses.includes(row.status));
    if (hit) return { operation: hit, read: last };
    await new Promise((r) => setTimeout(r, 10));
  }
  return null;
}
const evidence = {
  instrument: 'f04-unknown-proof',
  basis: {
    leaseWaitMs: LEASE_WAIT_MS,
    // A 档是崩溃回收出来的真 unknown；B 档要抢毫秒级窗口，量没量到写在 rounds 里。
    unknownTurnProducer: '真 SIGKILL 持有 lease 的后端，重启后由服务端回收',
  },
  rounds: {},
};

// ── 两档共用一台后端：`F04_PHASE=card` 只量审批卡（快，不等 lease），默认量 unknown（要崩一次） ──
// 第 3 趟试过「先写一笔再跑慢命令」的两回合排轮，结果桩的**请求轮次对不齐**（工具轮 + 收尾
// 文字轮之外还会多要一次补全），第二回合根本没拿到工具 —— 那是量具的缺陷，不是产品的。
// 所以两档各自起自己的桩计划，一次只跑一档。
const PHASE = (process.env.F04_PHASE ?? 'unknown').trim();

const WRITE_CALL = {
  id: 'call_write_once',
  function: {
    name: 'write_file',
    arguments: {
      path: 'notes/f04-approval-card.md',
      content: '审批卡要说出这一笔的目标与版本。\n'.repeat(30),
      mode: 'replace',
    },
  },
};
const BASH_CALL = {
  id: 'call_bash_slow',
  function: {
    name: 'run_bash',
    arguments: { command: 'sleep 20', cwd: '.', timeout_seconds: 25, max_output_chars: 20000 },
  },
};

const plan = writePlan(`plan-${PHASE}.json`, [[PHASE === 'card' ? WRITE_CALL : BASH_CALL]]);
const stub = startStubProvider({
  python,
  port: STUB_PORT,
  text: '先跑一条慢命令。',
  delaySeconds: 1,
  toolPlanFile: plan,
});
if (!(await waitStubReady(stub.origin ?? `http://127.0.0.1:${STUB_PORT}`))) {
  console.log('!! 桩服务没就绪，A/B 两档都造不出来，直接退出');
  evidence.rounds.stubReady = false;
} else {
  await pointAtStub(STUB_PORT);

  if (PHASE === 'card') {
    // F01 那一趟的审批卡读数是 `propose_agent_memory`（参数只有字符串），当时就记下：
    // 「要判『审批卡有没有说出实际目标 / 来源 / 版本』必须换成写文件类工具再量一次」。
    // 这一档就是那次补量：真后端、真批准卡、真展开。
    const sessionId = await newSession('F04-审批卡这一格', 'ask');
    const turn = await send(sessionId, '把这一段记到 notes/f04-approval-card.md。');
    const browser = await launchBrowser();
    const { ctx, page } = await openWorkspace(browser, {
      origin,
      viewport: { width: 1440, height: 900 },
      theme: 'light',
    });
    const picked = await pickTask(page, 'F04-审批卡这一格');
    let cardFound = false;
    try {
      await page.waitForSelector('[data-outcome="waiting"]', { timeout: 40_000 });
      cardFound = true;
    } catch {
      cardFound = false;
    }
    const card = cardFound
      ? await page.evaluate(() => {
          const row = document.querySelector('[data-outcome="waiting"]');
          const text = (node) => (node?.textContent ?? '').trim();
          const before = {
            text: text(row).slice(0, 400),
            showsTarget: /notes\/f04-approval-card\.md/.test(text(row)),
            showsVersion: /版本/.test(text(row)),
            buttons: [...(row?.querySelectorAll('button') ?? [])].map((b) => b.textContent?.trim() ?? ''),
            previewChars: text(row).length,
          };
          const expand = [...(row?.querySelectorAll('button') ?? [])].find((b) =>
            /展开完整(正文|预览)/.test(b.textContent ?? ''),
          );
          expand?.click();
          return { before, expanded: null, expandOffered: !!expand };
        })
      : null;
    // 展开要另走一次：上面那次 evaluate 里点开的重渲染还没落地。
    const afterExpand = cardFound
      ? await page.evaluate(() => {
          const row = document.querySelector('[data-outcome="waiting"]');
          const text = (row?.textContent ?? '').trim();
          return {
            previewChars: text.length,
            mentionsContent: text.includes('审批卡要说出这一笔的目标与版本'),
            collapseOffered: [...(row?.querySelectorAll('button') ?? [])].some((b) =>
              /收起完整(正文|预览)/.test(b.textContent ?? ''),
            ),
            approveStillThere: [...(row?.querySelectorAll('button') ?? [])].some((b) =>
              /批准/.test(b.textContent ?? ''),
            ),
          };
        })
      : null;
    const durable = await (async () => {
      const res = await api.get(`/api/agent/sessions/${sessionId}?${q}`);
      const body = await res.json();
      const row = (body.turns ?? []).find((item) => item.id === turn);
      const pending = row?.pending_interaction ?? null;
      const items = Array.isArray(pending?.items) ? pending.items : [];
      return {
        turnStatus: row?.status ?? null,
        pendingKind: pending?.kind ?? null,
        toolNames: items.map((item) => item.tool_name ?? null),
        targets: items.map((item) => (item.preview?.target ?? item.args?.path) ?? null),
        versions: items.map((item) => item.version ?? item.preview?.version ?? null),
        previewLengths: items.map((item) => String(item.preview ?? '').length),
      };
    })();
    await page.screenshot({ path: join(OUT, 'f04-approval-card.png') }).catch(() => {});
    evidence.rounds.card = { session: sessionId, turn, picked, cardFound, card, afterExpand, durable };
    await ctx.close();
    await browser.close();
    stub?.child?.kill('SIGTERM');
    await api.dispose().catch(() => {});
    writeFileSync(join(OUT, `f04-${PHASE}-proof.json`), JSON.stringify(evidence, null, 2), 'utf8');
    console.log(JSON.stringify(evidence.rounds.card, null, 2).slice(0, 2500));
    process.exit(0);
  }

  const sessionId = await newSession('F04-落盘记录这一格', 'full');
  const turnBash = await send(sessionId, '跑一条慢命令，然后告诉我结果。');
  const inFlight = await waitForOperation(sessionId, turnBash, ['planned', 'running'], 90_000);
  evidence.rounds.bash = {
    turnBash,
    caughtWhile: inFlight?.operation?.status ?? null,
    tool: inFlight?.operation?.tool_name ?? null,
  };

  await backend.kill();
  console.log('后端已 SIGKILL，等 lease 过期…');
  await new Promise((r) => setTimeout(r, LEASE_WAIT_MS));
  const restarted = await backend.restart();

  const afterBash = await ops(sessionId, turnBash);
  const sessionA = sessionId;
  const turnA = turnBash;
  evidence.rounds.A = { sessionA, turnA };
  evidence.rounds.A.operationsAfterRecovery = afterBash.operations.map((row) => ({
    tool_name: row.tool_name,
    status: row.status,
    target: row.preview?.target ?? null,
  }));
  const turnStatuses = await (async () => {
    const res = await api.get(`/api/agent/sessions/${sessionId}?${q}`);
    const body = await res.json();
    return (body.turns ?? []).map((row) => `${row.id.slice(-6)}:${row.status}`);
  })();
  evidence.rounds.turnStatusesAfterRecovery = turnStatuses;
  const browser = await launchBrowser();
  const { ctx, page } = await openWorkspace(browser, {
    origin,
    viewport: { width: 1440, height: 900 },
    theme: 'light',
  });

  // A 档：unknown 卡片 + 展开真记录 + 真 409
  const pickedA = await pickTask(page, 'F04-落盘记录这一格');
  let unknownVisible = false;
  try {
    await page.waitForSelector('[data-outcome="unknown"]', { timeout: 20_000 });
    unknownVisible = true;
  } catch {
    unknownVisible = false;
  }
  const beforeOpen = await page.evaluate(() => {
    const card = document.querySelector('[data-outcome="unknown"]');
    const buttons = [...(card?.querySelectorAll('button') ?? [])].map((b) => b.textContent?.trim() ?? '');
    return {
      cardText: card?.textContent?.trim().slice(0, 240) ?? null,
      retryOffered: buttons.some((t) => /重试/.test(t)),
      disclosureButtons: buttons.filter((t) => /落盘记录/.test(t)),
    };
  });
  try {
    await page.getByRole('button', { name: /查这一笔的落盘记录/ }).click({ timeout: 10_000 });
  } catch (error) {
    evidence.rounds.A.disclosureMissing = String(error?.message ?? error).slice(0, 200);
  }
  await page.waitForTimeout(1_200);
  const afterOpen = await page.evaluate(() => {
    const list = document.querySelector('[data-testid="operation-list"]');
    const buttons = [...(list?.querySelectorAll('button') ?? [])].map((b) => b.textContent?.trim() ?? '');
    return {
      listText: list?.textContent?.trim().slice(0, 300) ?? null,
      verdictButtons: buttons.filter((t) => /已经落地|没有落地/.test(t)),
      readFailedText: document.querySelector('[data-testid="operation-read-failed"]')?.textContent?.trim() ?? null,
    };
  });
  // 客户端那两个请求在真浏览器同源下各走一次：读回真 HTTP 码与真应答。
  const wire = await page
    .evaluate(async (args) => {
      const read = await fetch(
        `/api/agent/sessions/${args.sessionA}/turns/${args.turnA}/operations?${args.q}`,
      );
      const readBody = await read.json().catch(() => null);
      const op = (readBody?.operations ?? [])[0];
      const write = await fetch(
        `/api/agent/sessions/${args.sessionA}/turns/${args.turnA}/operations/${op?.operation_id}/reconcile?${args.q}`,
        {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ decision: 'not_applied' }),
        },
      );
      return {
        readStatus: read.status,
        readOpStatuses: (readBody?.operations ?? []).map((row) => `${row.tool_name}:${row.status}`),
        writeStatus: write.status,
        writeBody: await write.text().catch(() => ''),
      };
    }, { sessionA, turnA, q })
    .catch((error) => ({ error: String(error?.message ?? error) }));

  evidence.rounds.A.screen = { pickedA, unknownVisible, beforeOpen, afterOpen, wire };

  // 同一会话里那一格**成功**的回合作对照：它不该有落盘记录出口，正文应当按 15px 排。
  const succeededRow = await page.evaluate(() => {
    const row = document.querySelector('li[data-outcome="succeeded"]');
    const body = row?.querySelector('[data-testid="answer-body"]');
    const style = body ? getComputedStyle(body) : null;
    return {
      present: !!row,
      hasDisclosure: [...(row?.querySelectorAll('button') ?? [])].some((b) =>
        /落盘记录/.test(b.textContent ?? ''),
      ),
      answerFontSize: style?.fontSize ?? null,
      answerWidth: body ? Math.round(body.getBoundingClientRect().width) : null,
    };
  });
  evidence.rounds.succeededRow = succeededRow;

  await page.screenshot({ path: join(OUT, 'f04-unknown-proof.png') }).catch(() => {});
  await ctx.close();
  await browser.close();
  if (restarted && restarted.exitCode === null) restarted.kill('SIGTERM');
}

stub?.child?.kill('SIGTERM');
// 原来那台已经被打死了，绝不能再 `backend.kill()`：它的 `once('exit')` 早就发完了，
// 第二次调用永远等不到回调。收尾只丢 API 上下文。
await api.dispose().catch(() => {});

writeFileSync(join(OUT, 'f04-unknown-proof.json'), JSON.stringify(evidence, null, 2), 'utf8');
console.log(JSON.stringify(evidence, null, 2).slice(0, 4000));
