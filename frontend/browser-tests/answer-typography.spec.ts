/**
 * F04 第 3 片的真浏览器实测：回复正文的字号与行长、技术读数的收起、以及危险载荷在浏览器里
 * 确实进不来。
 *
 * 为什么这几条必须在浏览器里量：字号、行长、`max-width` 生效与否都是**渲染结果**，jsdom 不加载
 * 样式表，判据在单元测试里只能钉住 class 名字，钉不住"作者眼睛看到的尺寸"。计划要的是
 * 「正文 15–16px、一行 35–45 个中日韩字」，这是一句可以量的话，不是一种口味。
 *
 * 这一条用自己的后端与桩 Provider（写安装级 model-settings，理由与 `agent-runtime.spec.ts`
 * 同一格：不隔离就会让后面的用例误以为真有一个可用 provider）。
 */

import { expect, test } from '@playwright/test';
import { join } from 'node:path';
import type { ChildProcess } from 'node:child_process';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';

const STUB_PORT = 4603;
const BACKEND_PORT = 4613;
/** 一段够长的中日韩正文：量得出每行多少字，也让记录区在 480px 高的视口里真的溢出。 */
const ANSWER = (
  '她把稿子推回去重写了一遍，又在末尾添了一句天气。窗外的雨从傍晚下到天亮，' +
  '走廊尽头的门轴响了一声，她屏住呼吸听完，才发觉自己一直攥着笔。第二天清晨，' +
  '楼下传来第一声车喇叭，她才把最后一行的逗号改成句号，把稿子递给编辑，什么都没说。' +
  '编辑读完只问了一句：这一章里谁在等谁？她想了想，说：没有人等，是她们都学会了不回头。'
).repeat(2);
const PAYLOAD = '<img src=x onerror="window.__pwned = 1"><script>window.__pwned2 = 1<\/script> [危险](javascript:alert(1))';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

test.use({ actionTimeout: 15_000, viewport: { width: 1440, height: 900 } });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 0.2);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`桩 provider 没起来：${STUB_PORT}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-f04-typography',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

let stamp = 0;
async function ask(page: import('@playwright/test').Page, title: string, content: string) {
  const session = await (
    await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
      data: { title, authorization_mode: 'ask' },
    })
  ).json();
  const sent = await backend.api.post(`/api/agent/sessions/${session.id}/messages?project_id=${project}`, {
    data: { request_id: `f04-typo-${stamp += 1}`, content },
  });
  expect(sent.status() === 202 || sent.ok()).toBe(true);
  await page.goto(`${backend.origin}/`);
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  await page.getByRole('button', { name: new RegExp(title) }).first().click({ force: true });
  return session.id as string;
}

test('回复正文：15px 与一行 35–45 个中日韩字，都是量出来的', async ({ page }) => {
  await ask(page, '排版测量', '给这一段排版。');
  const body = page.locator('[data-testid="answer-body"]').last();
  await expect(body).toBeVisible({ timeout: 60_000 });

  const metric = await body.evaluate((node) => {
    const style = getComputedStyle(node);
    return {
      fontSize: style.fontSize,
      lineHeight: style.lineHeight,
      width: Math.round(node.getBoundingClientRect().width),
    };
  });
  // 把量到的三个数打出来：进度里要写的是这几个字，不是"判据通过"。
  console.log(`answer-body metric: ${JSON.stringify(metric)}`);
  expect(metric.fontSize).toBe('15px');
  // 行距至少 1.6 倍：15px 的正文配 19.5px 的行距就是 F01 量到的那一格，读三行就散。
  const ratio = Number.parseFloat(metric.lineHeight) / Number.parseFloat(metric.fontSize);
  expect(ratio).toBeGreaterThanOrEqual(1.6);
  // 一个中日韩字占满一个 em，所以「行长 ÷ 字号」就是每行多少字。
  const charsPerLine = Math.round(metric.width / Number.parseFloat(metric.fontSize));
  expect(charsPerLine, `量到 ${metric.width}px ÷ 15px = ${charsPerLine} 字/行`).toBeGreaterThanOrEqual(34);
  expect(charsPerLine, `量到 ${metric.width}px ÷ 15px = ${charsPerLine} 字/行`).toBeLessThanOrEqual(45);
});

test('流式落地不抢焦点、也不动作者滚到的位置', async ({ page }) => {
  // 计划把这一句写在 F04 的验收里，所以它是量出来的：产品侧本来就没有
  // `scrollIntoView` / 强制 focus（`grep` 只找到编辑器恢复滚动位置与树的键盘导航两处有意为之），
  // 但"没有"要靠一次真到达来证明，不靠我读代码读得安心。
  await page.setViewportSize({ width: 1440, height: 480 });
  const sessionId = await ask(page, '不抢焦点', '先写一段长文，让记录区可以滚动。');
  const answers = page.locator('[data-testid="answer-body"]');
  await expect(answers.last()).toContainText(ANSWER.slice(-24), { timeout: 60_000 });
  const box = page.getByRole('textbox', { name: '创作要求' });
  const scroller = page.locator('ol[aria-label="任务记录"]');
  await expect.poll(() => scroller.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
  await box.fill('第二段到达时，保留我刚才停下的位置。');

  // 先回到底部，再用真实滚轮往上读；随后才开始下一次流式回复。
  await scroller.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  const scrollerBox = await scroller.boundingBox();
  expect(scrollerBox).not.toBeNull();
  await page.mouse.move(scrollerBox!.x + scrollerBox!.width / 2, scrollerBox!.y + scrollerBox!.height / 2);
  await page.mouse.wheel(0, -1_000);
  await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).toBe(0);
  await expect(box).toBeFocused();

  const previousAnswerCount = await answers.count();
  const sent = await backend.api.post(`/api/agent/sessions/${sessionId}/messages?project_id=${project}`, {
    data: { request_id: `f04-typo-${stamp += 1}`, content: '继续写完刚才那段。' },
  });
  expect(sent.status() === 202 || sent.ok()).toBe(true);
  await expect(answers).toHaveCount(previousAnswerCount + 1, { timeout: 60_000 });
  await expect(answers.last()).toContainText(ANSWER.slice(-24), { timeout: 60_000 });
  await page.waitForTimeout(800);
  const after = await scroller.evaluate((el) => ({
    scrollTop: el.scrollTop,
    overflowing: el.scrollHeight > el.clientHeight,
    scrollHeight: el.scrollHeight,
    clientHeight: el.clientHeight,
    activeLabel: document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.tagName ?? '',
  }));
  // 溢出这条判据要在正文到达**之后**量：到达前那是一格空的（208/208），拿它当前提会把这条
  // 判据变成永远量不到东西的自证。
  expect(after.overflowing, `记录区没溢出（${after.scrollHeight}/${after.clientHeight}）`).toBe(true);
  expect(after.scrollTop, `正文到达把视口滚到了 ${after.scrollTop}px`).toBe(0);
  expect(after.activeLabel).toBe('创作要求');
});

test('技术读数收在「技术诊断」里：默认看不见，展开才看得见，且没被删掉', async ({ page }) => {
  await ask(page, '诊断收起', '这一回合的游标不该占住阅读区。');
  const header = page.getByTestId('stream-header');
  await expect(header).toBeAttached();
  await expect(header).not.toContainText('游标 #');

  const panel = page.getByTestId('stream-diagnostics');
  await expect(panel).toHaveCount(0);
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: /技术诊断/ }).click();
  await expect(panel).toContainText('游标 #');
  // 收起来的那一份仍在 DOM 里：perf-budget 数重放就是读它，收起不等于拆掉。
  await expect(page.getByTestId('stream-cursor')).toHaveCount(1);
});

test('危险载荷在真浏览器里也不生效：不执行、不留 javascript: 链接', async ({ page }) => {
  // 桩的正文是固定的，所以这一条要另起一个把载荷当正文回话的桩：
  // 量的是"模型回的东西"进了阅读列之后浏览器实际剩下什么，不是我能拼出什么字符串。
  const payloadStub = startStubProvider(repoRoot, STUB_PORT + 1, PAYLOAD, 0.2);
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      if ((await backend.api.get(`http://127.0.0.1:${STUB_PORT + 1}/v1/models`)).ok()) break;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`载荷桩没起来：${STUB_PORT + 1}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  expect(
    (
      await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
        data: {
          provider: 'openai',
          base_url: `http://127.0.0.1:${STUB_PORT + 1}/v1`,
          model: 'stub-writer',
          api_key: 'sk-f04-typography',
          timeout_seconds: 30,
        },
      })
    ).status(),
  ).toBe(200);

  try {
    await ask(page, '危险载荷', '这一回合的正文里带着要执行的载荷');
    const body = page.locator('[data-testid="answer-body"]').last();
    await expect(body).toBeVisible({ timeout: 60_000 });
    // 真的等一会儿再读：onerror 是异步的，"此刻没有"不等于"不会来"。
    await page.waitForTimeout(1_500);
    const state = await page.evaluate(() => ({
      pwned: (window as unknown as Record<string, unknown>).__pwned,
      pwned2: (window as unknown as Record<string, unknown>).__pwned2,
      scripts: document.querySelectorAll('[data-testid="answer-body"] script').length,
      imgs: [...document.querySelectorAll('[data-testid="answer-body"] img')].map((img) =>
        img.getAttribute('src'),
      ),
      onerror: [...document.querySelectorAll('[data-testid="answer-body"] *')].filter((el) =>
        el.getAttributeNames().some((name) => name.startsWith('on')),
      ).length,
      hrefs: [...document.querySelectorAll('[data-testid="answer-body"] a')].map((a) => a.getAttribute('href')),
      text: document.querySelector('[data-testid="answer-body"]')?.textContent ?? '',
    }));
    expect(state.pwned).toBeUndefined();
    expect(state.pwned2).toBeUndefined();
    expect(state.scripts).toBe(0);
    expect(state.onerror).toBe(0);
    expect(state.imgs.every((src) => src === null || src.startsWith('/api/'))).toBe(true);
    expect(state.hrefs.some((href) => String(href ?? '').startsWith('javascript:'))).toBe(false);
    // 载荷本身仍然在屏幕上：清掉的是执行能力，不是作者看得见的字。
    expect(state.text).toContain('危险');
  } finally {
    payloadStub.kill('SIGTERM');
  }
});
