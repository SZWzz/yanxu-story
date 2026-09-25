/**
 * F01 场景补采（第二趟）：把第一趟没造出来的四类界面状态真造出来，另加 unknown 与折叠选任务两格。
 *
 * 与 f01-baseline-capture.mjs 共用 f01-capture-lib.mjs（同一个临时后端起法、同一个开页口径）。
 * 这一趟会写安装级的 model-settings —— 只写在自己那个临时 vault 里，跑完随 vault 一起丢掉。
 *
 *   STORYIDE_PYTHON='<解释器>' node frontend/scripts/f01-scenario-capture.mjs
 */
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import {
  REPO_ROOT,
  bootBackend,
  launchBrowser,
  openWorkspace,
  requireInterpreter,
  startStubProvider,
  waitStubReady,
} from './f01-capture-lib.mjs';

const OUT = process.env.F01_OUT?.trim() || join(REPO_ROOT, 'docs/implementation/f01-baseline');
const python = requireInterpreter();
const backend = await bootBackend({ python, port: 4189, prefix: 'f01-scen' });
const { api, projectId, origin } = backend;
mkdirSync(OUT, { recursive: true });

const readings = [];
/**
 * 分档跑：E 要等 78 秒 lease、还要真打死后端，F04 之后只改 A/C 那一族时不该被它拖住。
 * `F01_PHASES=A,B,C,D` 只跑列出的档；不给就是全跑（含 E）。
 */
const PHASES = new Set(
  (process.env.F01_PHASES ?? 'A,B,C,D,E')
    .split(',')
    .map((s) => s.trim().toUpperCase())
    .filter(Boolean),
);
const willRun = (p) => PHASES.has(p);
let stamp = Date.now();
const rid = (tag) => `${tag}-${(stamp += 1)}`;

async function newSession(title, mode = 'ask') {
  const res = await api.post(`/api/agent/sessions?project_id=${encodeURIComponent(projectId)}`, {
    data: { title, authorization_mode: mode },
  });
  if (!res.ok()) throw new Error(`建任务失败 ${res.status()} ${await res.text()}`);
  return (await res.json()).id;
}

async function send(sessionId, content, workflow) {
  const res = await api.post(
    `/api/agent/sessions/${sessionId}/messages?project_id=${encodeURIComponent(projectId)}`,
    { data: { request_id: rid('msg'), content, ...(workflow ? { workflow } : {}) } },
  );
  if (!(res.status() === 202 || res.ok())) throw new Error(`发消息失败 ${res.status()} ${await res.text()}`);
  return (await res.json()).turn?.id ?? null;
}

async function pointAtStub(port) {
  const res = await api.put(`/api/story/model-settings?project_id=${encodeURIComponent(projectId)}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${port}/v1`,
      model: 'stub-writer',
      api_key: 'sk-f01-local-only',
      timeout_seconds: 30,
    },
  });
  if (!res.ok()) throw new Error(`接线失败 ${res.status()} ${await res.text()}`);
}

async function pickTask(page, title) {
  const row = page.getByRole('button', { name: new RegExp(title.slice(0, 8)) }).first();
  // 用 waitFor 而不是 count()：任务列表是一次在飞的 fetch，count() 会在它落地前返回 0，
  // 于是整趟量具在「没有选中任何任务」的界面上量出一堆 null —— 那是量具的竞态，不是产品的缺陷。
  try {
    await row.waitFor({ state: 'visible', timeout: 10_000 });
  } catch {
    return false;
  }
  await row.click({ force: true });
  await page.waitForTimeout(700);
  return true;
}

async function record(name, note, viewport, theme, page, extra = {}) {
  const shot = `${name}--${viewport}--${theme}.png`;
  await page.screenshot({ path: join(OUT, shot) });
  readings.push({ scenario: name, note, viewport, theme, shot, ...extra });
  console.log(`${name} @${viewport}/${theme}: ${JSON.stringify(extra.summary ?? {}).slice(0, 220)}`);
}

/** 卡片的真实可读性：预览有没有被截断、有没有说出目标与版本。 */
const cardProbe = () => {
  const card = document.querySelector('[data-outcome="waiting"]');
  const detail = card?.querySelector('[data-testid="interaction-detail"]');
  const textOf = (node) => (node?.textContent ?? '').trim();
  const clipped = (node) => {
    if (!node) return null;
    return node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1;
  };
  return {
    cardFound: !!card,
    cardText: textOf(card).slice(0, 260),
    detailText: textOf(detail).slice(0, 260),
    detailClipped: clipped(detail),
    buttons: [...(card?.querySelectorAll('button') ?? [])].map((b) => b.textContent?.trim() ?? b.getAttribute('aria-label')),
    showsVersion: /版本|version|fingerprint|指纹/i.test(textOf(card)),
    showsTarget: /目标|路径|document|章节/i.test(textOf(card)),
  };
};

const composerProbe = () => {
  const aside = document.getElementById('sidebar-task-list');
  const chip = [...document.querySelectorAll('[aria-label^="移除上下文"]')].map((n) => n.getAttribute('aria-label'));
  const contextRow = document.querySelector('ul[aria-label="本次请求的上下文"]');
  const ta = document.querySelector('textarea[aria-label="创作要求"]');
  const r = ta?.getBoundingClientRect();
  return {
    tasksInRail: aside ? aside.querySelectorAll('li').length : 0,
    contextChips: chip,
    contextRowVisible: !!contextRow,
    composer: r ? { y: Math.round(r.y), width: Math.round(r.width), distanceToViewportBottom: Math.round(window.innerHeight - r.bottom) } : null,
  };
};

const answerProbe = () => {
  // 正文那一块的实际行宽与字号：U07「没有阅读最大宽度」就量在这里。
  const candidates = [...document.querySelectorAll('section[aria-label="当前任务对话"] p, section[aria-label="当前任务对话"] div')];
  const paragraphs = candidates
    .map((node) => {
      const r = node.getBoundingClientRect();
      const own = [...node.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 200);
      return own ? { node, r } : null;
    })
    .filter(Boolean);
  const widest = paragraphs.sort((a, b) => b.r.width - a.r.width)[0];
  const charsPerLine = (() => {
    if (!widest) return null;
    const text = widest.node.textContent.trim();
    const firstLineEnd = text.indexOf('\n');
    const sample = firstLineEnd > 0 ? text.slice(0, firstLineEnd) : text;
    const style = getComputedStyle(widest.node);
    const width = widest.r.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    // 用「一行的像素宽 / 一个汉字的近似宽」估字数：字号即近似字宽（CJK 全角）。
    return Math.round(width / parseFloat(style.fontSize));
  })();
  return {
    paragraphsOver200: paragraphs.length,
    widest: widest
      ? {
          width: Math.round(widest.r.width),
          fontSize: getComputedStyle(widest.node).fontSize,
          lineHeight: getComputedStyle(widest.node).lineHeight,
          textLength: widest.node.textContent.trim().length,
        }
      : null,
    approxCjkCharsPerLine: charsPerLine,
    viewportWidth: window.innerWidth,
    pageScrollHeight: document.documentElement.scrollHeight,
  };
};

const browser = await launchBrowser();

// ── A 待审批 ────────────────────────────────────────────────────────────────
if (willRun('A')) {
  const planDir = mkdtempSync(join(tmpdir(), 'storyide-f01-plan-'));
  const planFile = join(planDir, 'plan.json');
  writeFileSync(
    planFile,
    JSON.stringify([
      [
        {
          id: 'call_mem_1',
          function: {
            name: 'propose_agent_memory',
            arguments: {
              kind: 'preference',
              content: '作者喜欢短句：这一段参数故意写得很长，看审批卡在展开之前能不能读完整。'.repeat(4),
            },
          },
        },
      ],
    ]),
    'utf8',
  );
  const stub = startStubProvider({ python, port: 4190, text: '先给一句正文，再提议记一条偏好。', delaySeconds: 1, toolPlanFile: planFile });
  if (!(await waitStubReady(stub.origin))) console.log('!! 桩没就绪，跳过 A');
  await pointAtStub(4190);
  const sessionId = await newSession('待审批场景');
  await send(sessionId, '记一下我的句式偏好。');
  for (const [viewport, theme] of [['1440x900', 'light'], ['1440x900', 'dark'], ['390x844', 'light']]) {
    const [w, h] = viewport.split('x').map(Number);
    const { ctx, page } = await openWorkspace(browser, { origin, viewport: { width: w, height: h }, theme });
    const picked = await pickTask(page, '待审批场景');
    let card = { cardFound: false };
    try {
      await page.waitForSelector('[data-outcome="waiting"]', { timeout: 25_000 });
      card = await page.evaluate(cardProbe);
    } catch {
      card = { cardFound: false, picked };
    }
    await record('s1-approval', '桩提出记忆 → 审批卡挂着', viewport, theme, page, {
      summary: card,
      composer: await page.evaluate(composerProbe),
    });
    await ctx.close();
  }
  stub.child.kill('SIGTERM');
}

// ── B 有选段 ────────────────────────────────────────────────────────────────
if (willRun('B')) {
  const name = `选段样例-${stamp}`;
  const content = '第一章 回信\n\n她把第三封信揉掉，只在草稿纸上留下半句。\n窗外的雨到后半夜才停。\n';
  const created = await api.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${encodeURIComponent(projectId)}`, {
    data: { content, if_absent: true, operation_id: `f01-${stamp}` },
  });
  if (!created.ok()) throw new Error(`建文档失败 ${created.status()} ${await created.text()}`);
  const [w, h] = [1440, 900];
  const { ctx, page } = await openWorkspace(browser, { origin, viewport: { width: w, height: h }, theme: 'light' });
  await page.getByRole('button', { name: '打开文稿' }).click();
  await page.waitForSelector('div[role="tree"][aria-label="项目文件"]');
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await editor.waitFor();
  const line = page.locator('.cm-line', { hasText: '她把第三封信揉掉' }).first();
  await line.click();
  await page.keyboard.press('Home');
  await page.keyboard.press('Shift+End');
  await page.waitForTimeout(600);
  const state = await page.evaluate(composerProbe);
  await record('s2-selection', '编辑器里选一整行 → 上下文标签', `${w}x${h}`, 'light', page, { summary: state });
  await ctx.close();
}

// ── C 断线 ──────────────────────────────────────────────────────────────────
if (willRun('C')) {
  const stub = startStubProvider({ python, port: 4191, text: '这一段要等六秒才回来，够作者看见断线态。', delaySeconds: 6 });
  if (!(await waitStubReady(stub.origin))) console.log('!! 桩没就绪，跳过 C');
  await pointAtStub(4191);
  const sessionId = await newSession('断线场景');
  await send(sessionId, '说吧，慢慢说。');
  const [w, h] = [1440, 900];
  /**
   * 前两趟用 `context.setOffline(true)` 掐一条**已经在跑**的 SSE —— 实测掐不住：
   * 离线序列里 1.2–5.2s 仍是「正在接收事件」，7.2s 起变「已连接」，因为回合就在离线窗口里正常跑完了。
   * 那是我的手法不成立，不是状态条撒谎。这一趟改成在流建立之前就拦掉它，断线才是真的断。
   */
  const STREAM = '**/api/agent/sessions/*/events/stream*';
  const ctx0 = await browser.newContext({ viewport: { width: w, height: h } });
  await ctx0.route(STREAM, (route) => route.abort('connectionrefused'));
  const page0 = await ctx0.newPage();
  await page0.goto(`${origin}/`, { waitUntil: 'domcontentloaded' });
  await page0.waitForSelector('aside[aria-label="项目与创作任务"]');
  const picked = await pickTask(page0, '断线场景');
  const timeline = [];
  for (let i = 0; i < 6; i += 1) {
    const status = await page0.evaluate(() => {
      const el = document.querySelector('[data-testid="stream-status"]');
      return el?.textContent?.trim().slice(0, 40) ?? null;
    });
    timeline.push({ atSeconds: i * 2, text: status });
    await page0.waitForTimeout(2000);
  }
  await record('s3-offline', '流建立前就拦断，看状态条怎么说', `${w}x${h}`, 'light', page0, {
    summary: {
      picked,
      last: timeline[timeline.length - 1],
      sawInterruptCopy: timeline.some((t) => /中断|续传|失败|未连接/.test(t.text ?? '')),
    },
    offlineTimeline: timeline,
  });
  await ctx0.close();
  // 恢复：不拦了再开一次，状态必须回到已连接/正在接收，否则「断线可恢复」这句不成立。
  const { ctx, page } = await openWorkspace(browser, { origin, viewport: { width: w, height: h }, theme: 'light' });
  await pickTask(page, '断线场景');
  await page.waitForTimeout(2500);
  const recovered = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="stream-status"]');
    return el?.textContent?.trim().slice(0, 40) ?? null;
  });
  readings[readings.length - 1].recoveredStatus = recovered;
  await ctx.close();
  stub.child.kill('SIGTERM');
}

// ── D 长内容 ────────────────────────────────────────────────────────────────
if (willRun('D')) {
  const long = Array.from({ length: 40 }, (_, i) => `第${i + 1}段：她把这些年攒下的信按日期排开，才发现自己一直没读懂落款。`).join('\n\n');
  const stub = startStubProvider({ python, port: 4192, text: long, delaySeconds: 1 });
  if (!(await waitStubReady(stub.origin))) console.log('!! 桩没就绪，跳过 D');
  await pointAtStub(4192);
  const sessionId = await newSession('长内容场景');
  await send(sessionId, '把这一章的正文都写出来。');
  for (const viewport of ['1440x900', '390x844']) {
    const [w, h] = viewport.split('x').map(Number);
    const { ctx, page } = await openWorkspace(browser, { origin, viewport: { width: w, height: h }, theme: 'light' });
    await pickTask(page, '长内容场景');
    let answer = {};
    try {
      await page.waitForFunction(() => document.body.innerText.includes('第40段'), null, { timeout: 25_000 });
      answer = await page.evaluate(answerProbe);
    } catch {
      answer = { neverArrived: true };
    }
    await record('s4-long-answer', '模型回 40 段长正文', viewport, 'light', page, { summary: answer });
    await ctx.close();
  }
  stub.child.kill('SIGTERM');
}

// ── E unknown（尽力而为：真打死进程再重启） ────────────────────────────────
if (willRun('E')) {
  const stub = startStubProvider({ python, port: 4193, text: '这一回合永远回不完。', delaySeconds: 120 });
  if (!(await waitStubReady(stub.origin))) console.log('!! 桩没就绪，跳过 E');
  await pointAtStub(4193);
  const sessionId = await newSession('unknown场景');
  await send(sessionId, '慢慢想，不着急。');
  await new Promise((r) => setTimeout(r, 3000));
  await backend.kill();
  console.log('后端已 SIGKILL，等 lease 过期（75s）…');
  await new Promise((r) => setTimeout(r, 75_000));
  const restarted = await backend.restart();
  const listed = await api.get(`/api/agent/sessions?project_id=${encodeURIComponent(projectId)}`);
  const [w, h] = [1440, 900];
  const { ctx, page } = await openWorkspace(browser, { origin, viewport: { width: w, height: h }, theme: 'light' });
  await pickTask(page, 'unknown场景');
  await page.waitForTimeout(1500);
  const seen = await page.evaluate(() => {
    const body = document.body.innerText;
    const card = document.querySelector('[data-outcome="unknown"]');
    const retry = [...document.querySelectorAll('button')].find((b) => /重试/.test(b.textContent ?? ''));
    return {
      unknownCard: !!card,
      cardText: card?.textContent?.trim().slice(0, 160) ?? null,
      saysUnconfirmed: body.includes('结果未确认'),
      retryOffered: !!retry,
      retryLabel: retry?.textContent?.trim() ?? null,
    };
  });
  await record('s5-unknown', '回合进行中打死后端，重启后看恢复', `${w}x${h}`, 'light', page, { summary: seen, listedOk: listed.ok() });
  await ctx.close();
  stub.child.kill('SIGTERM');
  if (restarted && restarted.exitCode === null) restarted.kill('SIGTERM');
}

await browser.close();
await backend.stop();

/**
 * 与上一次的分档结果合并：这一趟跑过的档位覆盖同名的旧读数，没跑的档位留着。
 * 不然 `F01_PHASES=C` 重采一档会把另外四档的截图对应记录抹掉。
 */
const SCENARIO_FILE = join(OUT, 'f01-scenarios.json');
let merged = readings;
try {
  const prior = JSON.parse(readFileSync(SCENARIO_FILE, 'utf8')).readings ?? [];
  const mine = new Set(readings.map((r) => `${r.scenario}|${r.viewport}|${r.theme}`));
  merged = [...prior.filter((r) => !mine.has(`${r.scenario}|${r.viewport}|${r.theme}`)), ...readings];
} catch {
  /* 第一次跑，没有旧文件可读 */
}
writeFileSync(
  SCENARIO_FILE,
  JSON.stringify({ generatedAt: new Date().toISOString(), phasesRun: [...PHASES], readings: merged }, null, 2),
  'utf8',
);
console.log(`\n场景采集完成：本趟 ${readings.length} 条 / 合计 ${merged.length} 条 → ${SCENARIO_FILE}`);
