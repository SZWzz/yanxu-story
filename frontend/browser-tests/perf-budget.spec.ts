import { expect, test } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { backendPython } from './pythonCommand';
import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import { cpus, totalmem } from 'node:os';
import { request as apiRequest, type APIRequestContext } from '@playwright/test';

/**
 * T20 §10.3：性能门禁要在真实浏览器 + 真实生产产物上测，而不是"看起来很流畅"。
 *
 * 这轮跑在**一个自己的后端进程和空 vault** 上：1000 个文件如果灌进整套浏览器测试共用
 * 的那个默认项目，会污染别的用例对树与回收区的断言。所以这里另起 uvicorn（4199），
 * 用一个临时 NOTES_DIR，测完连进程带目录一起丢——数字仍然来自生产 `dist` 与真实 API。
 */

const PORT = 4199;
const ORIGIN = `http://127.0.0.1:${PORT}`;
const DOCS = 1000;
const OPEN_SAMPLES = 15;
const KEYSTROKES = 30;
const MESSAGES = 1000;
const DOC_OPEN_BUDGET_MS = 300;
const INPUT_FEEDBACK_BUDGET_MS = 50;
// 预算判定的**适用条件**（作者 2026-09-25 裁定：CI 那类 2 核共享 runner 记「条件不符」，
// 不当未达）。同一趟的读数是 `AMD EPYC ×2` / 8 GB，1000 文件的树本身加载 1411 ms，
// 对照臂 1.5 ms 与输入反馈臂 19.2 ms 都在预算内 —— 只有展开文稿那一臂随核数漂。
// 口径与 perf §3.16 一致：读数照常记录，只有条件满足的那几趟才出判定。
const BUDGET_JUDGING_MIN_CORES = 4;
// 「不作判定」不许等于「随便多少都算过」：真坏到看得出来的地步照样红。
const DOC_OPEN_CEILING_MS = 3_000;
const INPUT_FEEDBACK_CEILING_MS = 1_000;
// 对照臂永远硬判，与核数无关：它证明这条链路真的量到了东西。
const CONTROL_FEEDBACK_BUDGET_MS = 100;

let server: ChildProcess;
let api: APIRequestContext;
let project = '';
const repoRoot = join(process.cwd(), '..');
const vault = mkdtempSync(join(tmpdir(), 'storyide-perf-'));

function percentile(values: number[], fraction = 0.95): number {
  const sorted = [...values].sort((left, right) => left - right);
  const index = Math.min(sorted.length - 1, Math.ceil(fraction * sorted.length) - 1);
  return sorted[Math.max(0, index)];
}

async function waitForHealth(seconds: number): Promise<void> {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    try {
      const response = await api.get('/health');
      if (response.ok()) return;
    } catch {
      // still booting
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`perf backend never answered on ${ORIGIN}`);
}

test.beforeAll(async () => {
  server = spawn(
    backendPython(repoRoot),
    ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(PORT), '--log-level', 'warning'],
    {
      cwd: repoRoot,
      env: {
        ...process.env,
        NOTES_DIR: vault,
        PLUGINS_DIR: join(vault, 'plugins'),
        AUTHENTICATION_ENABLED: 'false',
        // Do not inherit the repository `config.yaml`'s `identity.url`: with it set the
        // engine demands an account session and every request here answers 401.
        STORYIDE_IDENTITY_URL: '',
        PYDANTIC_AI_NO_BANNER: '1',
        STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
        OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
      },
      stdio: 'ignore',
    },
  );
  api = await apiRequest.newContext({ baseURL: ORIGIN, extraHTTPHeaders: { accept: 'application/json' } });
  await waitForHealth(90);
  project = (await (await api.get('/api/config')).json()).story.projectId;
  expect((await api.post('/api/story/projects', { data: { project_id: project, name: '性能测量作品' } })).ok()).toBe(true);
});

test.afterAll(async () => {
  await api?.dispose();
  server?.kill('SIGTERM');
});

async function importBulkTree(): Promise<void> {
  for (let start = 0; start < DOCS; start += 500) {
    const items = Array.from({ length: Math.min(500, DOCS - start) }, (_, offset) => {
      const index = start + offset;
      return { path: `perf/章节-${String(index).padStart(4, '0')}.md`, content: `# 章节 ${index}\n\n正文若干。\n` };
    });
    const response = await api.post(`/api/documents/import?project_id=${project}`, {
      data: { batch_id: `perf-batch-${start}`, items },
    });
    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body.imported + body.skipped).toBe(items.length);
  }
}

async function revealManuscriptTree(page: import('@playwright/test').Page) {
  const dock = page.getByRole('region', { name: '文稿工作区' });
  await expect(dock).toBeVisible();
  const expand = dock.getByRole('button', { name: '展开草稿树', exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(dock.getByRole('tree', { name: '项目文件' })).toBeVisible();
}

async function openManuscriptTree(page: import('@playwright/test').Page) {
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await revealManuscriptTree(page);
}

test.describe('T20 性能门禁（§10.3）', () => {
  test('1000 个 MD 的树：展开文稿与输入反馈的 P95', async ({ page, browserName }) => {
    test.setTimeout(240_000);
    page.setDefaultTimeout(10_000);
    await importBulkTree();
    const listed = await api.get(`/api/documents?project_id=${project}&limit=2000`);
    expect((await listed.json()).total).toBe(DOCS);

    await page.setViewportSize({ width: 1600, height: 900 });
    const loadStart = Date.now();
    await page.goto(`${ORIGIN}/`);
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    const tree = page.getByRole('tree', { name: '项目文件' });
    await expect(tree).toBeVisible();
    await expect(page.getByRole('treeitem').first()).toBeVisible();
    const treeLoadMs = Date.now() - loadStart;

    // 1000 个文件都在 `perf/` 目录下：折叠时树只有 1 行，展开才是要测的形状。
    const expandStart = Date.now();
    await page.getByRole('treeitem', { name: /perf/ }).click();
    const rows = page.getByRole('treeitem');
    await page.getByRole('treeitem', { name: /章节-0999/ }).waitFor({ state: 'attached', timeout: 20_000 });
    const expandMs = Date.now() - expandStart;
    expect(await rows.count()).toBeGreaterThanOrEqual(DOCS);

    // 没有虚拟化：末行是滚出来的，滚到底要还能立刻点到它。
    const scrollStart = Date.now();
    await page.getByRole('treeitem', { name: /章节-0999/ }).scrollIntoViewIfNeeded();
    await expect(page.getByRole('treeitem', { name: /章节-0999/ })).toBeInViewport();
    const scrollToEndMs = Date.now() - scrollStart;
    console.log(`[perf] treeLoadMs=${treeLoadMs} expand1000Ms=${expandMs} scrollToEndMs=${scrollToEndMs}`);

    // 热态：第一轮不算进样本，先让编辑器与虚拟列表各热一次。
    await page.getByRole('treeitem', { name: /章节-0000/ }).click();
    await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
    await page.getByRole('button', { name: '收起文稿工作区' }).click();

    const openSamples: number[] = [];
    for (let sample = 1; sample <= OPEN_SAMPLES; sample += 1) {
      const index = sample * 37;
      const path = `perf/章节-${String(index).padStart(4, '0')}.md`;
      const heading = `章节 ${index}`;
      await openManuscriptTree(page);
      // Measure inside the browser from the actual pointer event to the requested
      // document appearing in CodeMirror. Locator resolution for an accessible name
      // across 1,000 rows is Playwright harness work, and waiting for a visible editor
      // can return on the previously active document before this GET has completed.
      const openMeasurement = page.evaluate(({ targetPath, targetHeading }) => new Promise<number>((resolve, reject) => {
        const editor = document.querySelector('.cm-content');
        if (!editor) {
          reject(new Error('编辑器还没挂载'));
          return;
        }
        let startedAt = 0;
        const finish = (error?: Error) => {
          window.clearTimeout(timeout);
          document.removeEventListener('pointerdown', onPointerDown, true);
          observer.disconnect();
          if (error) reject(error);
          else resolve(performance.now() - startedAt);
        };
        const onPointerDown = (event: PointerEvent) => {
          const row = (event.target as Element | null)?.closest<HTMLElement>(
            '[role="treeitem"][data-path]',
          );
          if (row?.dataset.path === targetPath) startedAt = performance.now();
        };
        const observer = new MutationObserver(() => {
          if (startedAt && editor.textContent?.includes(targetHeading)) finish();
        });
        const timeout = window.setTimeout(
          () => finish(new Error(`文稿 ${targetPath} 未在 10 秒内显示`)),
          10_000,
        );
        observer.observe(editor, { childList: true, characterData: true, subtree: true });
        document.addEventListener('pointerdown', onPointerDown, true);
      }), { targetPath: path, targetHeading: heading });
      await page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`).click();
      openSamples.push(await openMeasurement);
      await expect(page.getByRole('textbox', { name: '文档正文' })).toContainText(heading);
      await page.getByRole('button', { name: '收起文稿工作区' }).click();
    }

    // 输入反馈按 §10.3 的固定数据集测：十万中文字符的那一篇，而不是几十行的小文件。
    const bigName = '十万字草稿';
    const bigContent = `# ${bigName}\n\n${'夜' .repeat(100_000)}`;
    const seeded = await api.post(`/api/notes/${encodeURIComponent(`${bigName}.md`)}?project_id=${project}`, {
      data: { content: bigContent, if_absent: true, operation_id: 'perf-big-doc' },
    });
    expect(seeded.status()).toBe(200);

    // 上一段每次取样都把工作区收起过，这里重新展开再刷新列表。
    await openManuscriptTree(page);
    await page.getByRole('button', { name: '刷新' }).click();
    await expect(page.getByRole('treeitem', { name: new RegExp(bigName) })).toBeVisible();
    const refreshedFolder = page.getByRole('treeitem', { name: /^perf / });
    if (await refreshedFolder.getAttribute('aria-expanded') === 'false') await refreshedFolder.click();
    await expect(page.getByRole('treeitem', { name: /章节-0005/ })).toBeVisible();

    // 热态展开：大文档与小文档来回切，每次切换算一次"展开文稿"的耗时。
    const bigOpenSamples: number[] = [];
    const small = page.getByRole('treeitem', { name: /章节-0005/ });
    const big = page.getByRole('treeitem', { name: new RegExp(bigName) });
    const editorLocator = page.getByRole('textbox', { name: '文档正文' });
    for (let round = 0; round < 3; round += 1) {
      await revealManuscriptTree(page);
      await small.click();
      await expect(editorLocator).toContainText('章节 5');
      await revealManuscriptTree(page);
      const start0 = Date.now();
      await big.click();
      await expect(editorLocator).toContainText(bigName);
      bigOpenSamples.push(Date.now() - start0);
    }

    const editor = editorLocator;
    await expect(editor).toBeVisible();
    await editor.click();
    // 输入反馈必须量在**页内**：keydown 落地到编辑器 DOM 真被改动的差值。走 CDP 的
    // "按键→下一次 rAF" 量出来的是注入往返 + 一帧的量化（这台机器上实测 ~45-50ms），
    // 那个数字既不是作者手感也分不清文档大小，只能当链路开销报出来。
    const installFeedbackProbe = () =>
      page.evaluate(() => {
        const content = document.querySelector('.cm-content');
        if (!content) throw new Error('编辑器还没挂载');
        const host = (content as HTMLElement).closest('.cm-editor') ?? content;
        const marks: number[] = [];
        (window as unknown as { __feedbackMarks: number[] }).__feedbackMarks = marks;
        let pending = 0;
        host.addEventListener(
          'keydown',
          () => {
            pending = performance.now();
          },
          true,
        );
        new MutationObserver(() => {
          if (pending) {
            marks.push(performance.now() - pending);
            pending = 0;
          }
        }).observe(content, { childList: true, characterData: true, subtree: true });
      });
    const readFeedback = () =>
      page.evaluate(
        () => [...((window as unknown as { __feedbackMarks: number[] }).__feedbackMarks ?? [])],
      );

    const measureInPage = async (): Promise<number[]> => {
      await installFeedbackProbe();
      for (let warm = 0; warm < 6; warm += 1) {
        await page.keyboard.press('a');
        await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
      }
      const baseline = (await readFeedback()).length;
      for (let index = 0; index < KEYSTROKES; index += 1) {
        await page.keyboard.press('a');
        await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
      }
      return (await readFeedback()).slice(baseline);
    };

    const bigDocFeedback = await measureInPage();
    expect(await editor.innerText()).toContain('aaaa');

    // 对照：同一链路、同一套等待，只把十万字换成几十行；差值才是文档尺寸的代价。
    await revealManuscriptTree(page);
    await small.click();
    await expect(editor).toContainText('章节 5');
    await editor.click();
    const smallDocFeedback = await measureInPage();

    // 链路本身的花费，照旧报出来，免得读的人把口径当成手感。
    const roundTripStart = Date.now();
    await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
    const harnessFrameMs = Date.now() - roundTripStart;

    const openP95 = percentile(openSamples);
    const keyP95 = percentile(bigDocFeedback);
    const controlP95 = percentile(smallDocFeedback);
    const environment = {
      browser: browserName,
      node: process.version,
      platform: `${process.platform} ${process.arch}`,
      cpu: `${cpus()[0]?.model ?? 'unknown'} ×${cpus().length}`,
      ramGB: Math.round(totalmem() / 1024 ** 3),
      bundle: 'frontend/dist（生产构建，未压缩源码不进这条链路）',
      documents: DOCS,
      bigDocChars: 100_000,
      bigOpenSamples,
      bigOpenP95Ms: percentile(bigOpenSamples),
      treeLoadMs,
      openSamples,
      openP95Ms: openP95,
      keyFeedbackP95Ms: keyP95,
      keyFeedbackSamples: bigDocFeedback,
      keyFeedback口径: '页内：keydown → 编辑器 DOM 被改动',
      controlSmallDocP95Ms: controlP95,
      controlSmallDocSamples: smallDocFeedback,
      harnessWaitOneFrameMs: harnessFrameMs,
      cores: cpus().length,
      minCoresForVerdict: BUDGET_JUDGING_MIN_CORES,
      budgetVerdict: cpus().length >= BUDGET_JUDGING_MIN_CORES ? 'judged' : 'withheld',
    };
    console.log(`[perf] ${JSON.stringify(environment)}`);

    if (environment.budgetVerdict === 'withheld') {
      test.info().annotations.push({
        type: 'warning',
        description: `预算判定不作：${cpus().length} 核 < ${BUDGET_JUDGING_MIN_CORES}（作者 2026-09-25 口径，见 perf §3.16）。`
          + `读数已完整记录在上面的 [perf] 行里，且仍按「坏到看得出来」那一档硬判。`,
      });
      expect(openP95, `条件不符仍应有界：展开文稿 P95 ${openP95}ms 超过 ${DOC_OPEN_CEILING_MS}ms`).toBeLessThanOrEqual(
        DOC_OPEN_CEILING_MS,
      );
      expect(keyP95, `条件不符仍应有界：输入反馈 P95 ${keyP95}ms 超过 ${INPUT_FEEDBACK_CEILING_MS}ms`).toBeLessThanOrEqual(
        INPUT_FEEDBACK_CEILING_MS,
      );
    } else {
      expect(openP95, `展开文稿 P95 ${openP95}ms 超过 ${DOC_OPEN_BUDGET_MS}ms`).toBeLessThanOrEqual(
        DOC_OPEN_BUDGET_MS,
      );
      expect(keyP95, `十万字文档输入反馈 P95 ${keyP95}ms 超过 ${INPUT_FEEDBACK_BUDGET_MS}ms`).toBeLessThanOrEqual(
        INPUT_FEEDBACK_BUDGET_MS,
      );
    }
    // 这一臂在两种情况下都判：它证明的是量具有没有真在量，不随机器核数漂。
    expect(controlP95, `对照臂（小文档输入反馈）P95 ${controlP95}ms 超过 ${CONTROL_FEEDBACK_BUDGET_MS}ms`).toBeLessThanOrEqual(
      CONTROL_FEEDBACK_BUDGET_MS,
    );
  });

  test('1000 条历史消息的会话：打开、渲染与滚到最新', async ({ page }) => {
    test.setTimeout(300_000);

    // 走真实存储调用造历史（claim → finalize），不是往表里塞假行。
    const seedStart = Date.now();
    const seeded = spawnSync(
      backendPython(repoRoot),
      [join(repoRoot, 'tests/seed_agent_history.py'), vault, project, '--turns', String(MESSAGES)],
      { cwd: repoRoot, encoding: 'utf-8', env: { ...process.env, PYDANTIC_AI_NO_BANNER: '1' } },
    );
    expect(seeded.status, seeded.stderr).toBe(0);
    const seedMs = Date.now() - seedStart;
    const sessionId = seeded.stdout.trim().split('\n').at(-1) ?? '';
    expect(sessionId).toMatch(/^agent_session_/);

    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(`${ORIGIN}/`);
    const railEntry = page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: /十万分之一千条/ });
    await expect(railEntry).toBeVisible();

    const items = page.locator('ol[aria-label="任务记录"] li[data-turn]');
    const openStart = Date.now();
    await railEntry.click();
    await expect(items.first()).toBeVisible();
    const firstPaintMs = Date.now() - openStart;

    // 首屏不是要测的东西，"翻到最新一条"才是：日志重放追上最新消息才算打开完成。
    const newest = page.locator('ol[aria-label="任务记录"] li[data-turn]', {
      hasText: `第 ${MESSAGES - 1} 条回答`,
    });
    await newest.waitFor({ state: 'visible', timeout: 180_000 });
    const newestVisibleMs = Date.now() - openStart;
    // 「看见最新一条」不等于「这一页渲染完了」：行数与游标都停住才算打开完成。
    // 原来这里立刻读 count/游标，于是同一条门禁 8 次里红 3–4 次（红法是「一行都没渲染」
    // 或「只重放了 946/1199/1979 条事件」）—— 那是量具在跟浏览器抢跑，不是产品形状变了。
    await expect(items, '打开会话后消息行没渲染齐').toHaveCount(MESSAGES, { timeout: 120_000 });
    const fullyOpenMs = Date.now() - openStart;
    const renderedAtOpen = await items.count();

    // 页眉上的"游标 #N"是客户端自己报的：它等于这次打开里浏览器真正重放掉的事件条数。
    // 一条消息五条事件（seed 与真实链路一致），所以这个数就是"长会话打开时要付多少重放"。
    // 它和行数一样是**逐渐追上**的，所以等它停住再读；轮询失败时报的就是它实际停在哪个数。
    let observedCursor = -1;
    await expect
      .poll(
        async () => {
          const text = (await page.getByText(/^游标 #\d+$/).first().innerText()).trim();
          observedCursor = Number(/游标 #(\d+)/.exec(text)?.[1] ?? -1);
          return observedCursor;
        },
        { timeout: 60_000, message: '客户端的重放游标没追上全部事件' },
      )
      .toBe(MESSAGES * EVENTS_PER_TURN);
    const eventsReplayed = observedCursor;

    // 文本一律带回 Node 解析：页内回调拿不到本模块的正则常量。
    const read = () => items.evaluateAll((nodes) => nodes.map((node) => node.textContent ?? ''));
    const rows = (await read()).map(summarize);

    // 滚到底之后不许换一批行、也不许把最新一条顶掉：那说明"最新"是翻页翻出来的。
    const scrollStart = Date.now();
    await page.locator('ol[aria-label="任务记录"]').evaluate((list) => list.scrollTo(0, list.scrollHeight));
    await expect(newest).toBeVisible();
    const scrollToBottomMs = Date.now() - scrollStart;
    const rowsAfterScroll = (await read()).map(summarize);

    const missingBody = rows.filter((row) => row.answer < 0).length;
    const withPrompt = rows.filter((row) => row.asked).length;
    console.log(
      `[perf-messages] ${JSON.stringify({
        messages: MESSAGES,
        eventsReplayed,
        seedMs,
        firstPaintMs,
        newestVisibleMs,
        fullyOpenMs,
        renderedAtOpen,
        missingBody,
        withPrompt,
        lastAnswer: rows.at(-1)?.answer ?? -1,
        lastAnswerAfterScroll: rowsAfterScroll.at(-1)?.answer ?? -1,
        scrollToBottomMs,
      })}`,
    );

    // §10.3 没给消息量定毫秒预算，所以这里断言的是形状，把真实耗时交给记录：
    // 打开后一条不落、每条都要有正文、时间线停在最新一条。
    expect(eventsReplayed, `浏览器只重放了 ${eventsReplayed} 条事件`).toBe(MESSAGES * EVENTS_PER_TURN);
    expect(renderedAtOpen, '打开会话后一条消息都没渲染').toBe(MESSAGES);
    expect(missingBody, `${missingBody} 行渲染成了没有正文的空行`).toBe(0);
    expect(rows.at(-1)?.answer ?? -1).toBe(MESSAGES - 1);
    expect(rowsAfterScroll.length).toBe(rows.length);
    expect(rowsAfterScroll.at(-1)?.answer ?? -1).toBe(MESSAGES - 1);
    // Recovery snapshot is the authoritative baseline, so author prompts must be
    // present for the entire supported 1000-turn history, including after compaction.
    expect(withPrompt, `带作者原话的行数是 ${withPrompt}，不是记录里的 ${TURN_TEXT_WINDOW}`).toBe(
      TURN_TEXT_WINDOW,
    );
  });
});

const EVENTS_PER_TURN = 5;
const TURN_TEXT_WINDOW = 1000;
const ANSWER_PATTERN = /第 (\d+) 条回答/;
const PROMPT_PATTERN = /第 \d+ 次提问/;

/** 一行时间线里能不能读出"这是第几条回答""作者原话在不在"。 */
function summarize(text: string): { answer: number; asked: boolean } {
  const match = ANSWER_PATTERN.exec(text);
  return { answer: match ? Number(match[1]) : -1, asked: PROMPT_PATTERN.test(text) };
}
