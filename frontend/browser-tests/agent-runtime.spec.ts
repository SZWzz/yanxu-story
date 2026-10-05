import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { chooseWorkflow } from './composerCommands';

/**
 * T20 §10.1「另跑」的两条：Agent 运行时人工改稿、断线重连。
 *
 * 两条都要"回合还没结束"这个时间窗，所以桩端点带 `--delay` 把请求按住（`tests/stub_openai_server.py`
 * 里唯一被伪装的量是时间，与 TTL 同类）。模型走生产路径：`agent_harness.py:432` 拒的是注入假模型，
 * 不是说真话的端点。**固定句子不构成真实创作质量证据。**
 */

const STUB_PORT = 4601;
const BACKEND_PORT = 4612;
const ANSWER = '她屏住呼吸，听见门轴响了一声。';
const ORIGINAL = '# 第二章\n\n窗外的雨从傍晚下到天亮。\n她把稿子推回去重写了一遍。\n';
const PASSAGE = '她把稿子推回去重写了一遍。';
const MANUAL = '门口多了一双湿透的鞋。';

const repoRoot = join(process.cwd(), '..');
let stub: ChildProcess;
let backend: IsolatedBackend;
let project = '';

// 与 novel-workflow 同一个理由：这两条都写安装级的模型设置，必须用自己的后端与空 vault，
// 否则后面的用例会以为存在一个可用的 provider。
test.use({ actionTimeout: 15_000 });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT);
  stub = startStubProvider(repoRoot, STUB_PORT, ANSWER, 6);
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
  const configured = await backend.api.put(`/api/story/model-settings?project_id=${project}`, {
    data: {
      provider: 'openai',
      base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
      model: 'stub-writer',
      api_key: 'sk-runtime-canary',
      timeout_seconds: 30,
    },
  });
  expect(configured.status()).toBe(200);
});

test.afterAll(async () => {
  stub?.kill('SIGTERM');
  await backend?.stop();
});

async function noteText(path: string): Promise<string> {
  const response = await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
  expect(response.status()).toBe(200);
  return String((await response.json()).content ?? '');
}

async function startRewrite(page: import('@playwright/test').Page, stamp: string) {
  const path = `运行时${stamp}.md`;
  const seeded = await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, {
    data: { content: ORIGINAL, if_absent: true, operation_id: `rt-seed-${stamp}` },
  });
  expect(seeded.status()).toBe(200);

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${backend.origin}/`);
  await page.getByRole('button', { name: '打开文稿', exact: true }).click();
  const row = page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`);
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(row).toBeVisible();
  await row.click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();

  await page.locator('.cm-line', { hasText: PASSAGE }).click();
  await page.keyboard.press('Home');
  await page.keyboard.down('Shift');
  await page.keyboard.press('End');
  await page.keyboard.up('Shift');
  const start = ORIGINAL.indexOf(PASSAGE);
  await expect(
    page.getByText(`选段：${path} 第 ${start + 1}–${start + PASSAGE.length} 字`, { exact: false }),
  ).toBeVisible();

  await page.getByRole('complementary', { name: '项目与创作任务' }).getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
  await chooseWorkflow(page, '局部重写');
  await page.getByLabel('创作要求').fill('把这一句收紧。');
  const sent = page.waitForRequest(
    (req) => req.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(req.url()).pathname),
  );
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const session = new URL((await sent).url()).pathname.split('/')[4];
  return { path, editor, session };
}

test.describe('T20 §10.1 运行时形状', () => {
  test('Agent 还在跑的时候作者改稿：改动保住，成果不许覆盖他', async ({ page }) => {
    test.setTimeout(180_000);
    // testId 以文件名开头，取前缀会让同文件的两个用例撞名（撞过一次：第二个用例的播种
    // 变成了同一 operation_id 的重放），所以取尾巴。
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const { path, editor, session } = await startRewrite(page, stamp);

    // 回合在跑（桩按住 6 秒）。这期间作者敲字并让自动保存落地。
    await editor.click();
    await page.keyboard.press('Control+End');
    await page.keyboard.type(`\n${MANUAL}`);
    await expect(page.getByText(/已保存|已同步/).first()).toBeVisible({ timeout: 20_000 });
    const midRun = await noteText(path);
    expect(midRun).toContain(MANUAL);

    const card = page.locator('[data-artifact]').first();
    await expect(card, '回合没有产出成果卡片').toBeVisible({ timeout: 60_000 });

    // 对比：作者已经写过一版，成果的 base_fingerprint 已经过期 —— 服务端必须这么说。
    await card.getByRole('button', { name: /对比目标/ }).click();
    const refused = page.getByTestId('artifact-refused');
    await expect(refused).toBeVisible({ timeout: 20_000 });
    // 界面说的是人话，机器码在服务的回答里：两边都要对上同一个原因。
    await expect(refused).toContainText('目标已经不是引用时的那一版');
    const preview = await backend.api.get(
      `/api/agent/sessions/${session}/artifacts/${(await card.getAttribute('data-artifact')) ?? ''}/apply-preview?project_id=${project}&artifact_version=${encodeURIComponent((await card.getAttribute('data-version')) ?? '1')}`,
    );
    // 预览这一侧的机器码是 `stale`（引用时的那一段已经不是现在的内容）；
    // `stale_version` 是 apply 那一侧的 CAS 不匹配。两个都在这条上量到才算对上。
    expect(((await preview.json()) as { status?: string }).status).toBe('stale');
    await expect(card.getByRole('button', { name: /应用到目标文档/ })).toHaveCount(0);

    // 零容忍那两条：没批准的写入一次都没发生，作者的改动一个字都没丢。
    const after = await noteText(path);
    expect(after).toContain(MANUAL);
    expect(after).not.toContain(ANSWER);
    const applied = await backend.api.post(
      `/api/agent/sessions/${session}/artifacts/${(await card.getAttribute('data-artifact')) ?? ''}/apply?project_id=${project}`,
      { data: { artifact_version: 1, request_id: `force-${stamp}` } },
    );
    expect(applied.status()).toBeLessThan(500);
    const appliedBody = (await applied.json()) as { status?: string; detail?: { code?: string } };
    expect(appliedBody.status ?? appliedBody.detail?.code).not.toBe('applied');
    expect(['stale', 'stale_version']).toContain(appliedBody.status);
    expect(await noteText(path)).toContain(MANUAL);
  });

  test('断线之后重连：同一条流补上缺的，回合不翻倍', async ({ page }) => {
    test.setTimeout(180_000);
    // testId 以文件名开头，取前缀会让同文件的两个用例撞名（撞过一次：第二个用例的播种
    // 变成了同一 operation_id 的重放），所以取尾巴。
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const { session } = await startRewrite(page, stamp);

    // 掐掉浏览器网络：正在跑的 SSE 一定会断，恢复之后必须从游标续上而不是重开一份。
    await page.context().setOffline(true);
    await page.waitForTimeout(2_000);
    await page.context().setOffline(false);

    await expect(page.locator('ol[aria-label="任务记录"]').getByText(ANSWER).first()).toBeVisible({
      timeout: 90_000,
    });
    const turnRows = await page.locator('ol[aria-label="任务记录"] li[data-turn]').count();
    expect(turnRows).toBe(1);

    // 续传是从游标接着读，不是把整个会话再拉一遍：服务端只发过一次这一回合。
    const timeline = await (await backend.api.get(`/api/agent/sessions/${session}?project_id=${project}`)).json();
    expect(timeline.turns.length).toBe(1);
    expect(timeline.turns[0].assistant_text).toBe(ANSWER);
    await expect(page.getByText(/事件流读取失败|需要登录/)).toHaveCount(0);
  });
});
