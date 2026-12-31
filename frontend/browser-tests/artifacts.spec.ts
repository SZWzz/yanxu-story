import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { join } from 'node:path';

import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { chooseWorkflow } from './composerCommands';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { fillSidebarSearch } from './sidebar';

/**
 * T15: the reviewable objects a session produced, against the real backend.
 *
 * The property a unit test cannot show is the one this screen exists for: reading,
 * revising and throwing away a candidate must not touch a single file in the vault.
 * Only a real server with a real tree can answer that, so both cases below compare the
 * server's own document list before and after the author works with the Agent.
 *
 * T16 exercises the explicit apply action in the draft review dock.
 */

let project = '';

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

async function documentPaths(request: import('@playwright/test').APIRequestContext) {
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  return (listing.documents as { path: string }[]).map((item) => item.path).sort();
}

async function openWorkspace(page: import('@playwright/test').Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
}

test('opening a task asks the server what it produced, and renders nothing it does not have', async ({
  page,
  request,
}) => {
  const title = `成果空列表 ${test.info().testId.replace(/[^\p{L}\p{N}]+/gu, '')}`;
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } });
  expect(created.status()).toBe(200);

  const asked = page.waitForRequest((req) => new URL(req.url()).pathname.endsWith('/artifacts'));
  await openWorkspace(page);
  await fillSidebarSearch(page, title);
  await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();

  const sent = await asked;
  const url = new URL(sent.url());
  expect(url.searchParams.get('project_id')).toBe(project);
  expect(url.pathname).toContain('/api/agent/sessions/');

  // An empty list is silence, not a placeholder card and not an invented artifact.
  await expect(page.locator('[data-artifact]')).toHaveCount(0);
  await expect(page.getByTestId('draft-review-trigger')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /应用/ })).toHaveCount(0);
});

test('reading and refusing to act on the Agent answer writes no file into the vault', async ({
  page,
  request,
}) => {
  const before = await documentPaths(request);
  const stamp = `成果不落盘 ${test.info().testId.replace(/[^\p{L}\p{N}]+/gu, '')}`;
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title: stamp },
  });
  const session = await created.json();

  await openWorkspace(page);
  await fillSidebarSearch(page, stamp);
  await page.locator('#sidebar-task-list li').filter({ hasText: stamp }).getByTestId('sidebar-task-select').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  await page.getByLabel('创作要求').fill('把这一章的结尾改写得更冷');
  await page.getByRole('button', { name: '发送' }).click();
  // The server's honest answer in this vault: there is no model configured.
  await page.getByText('错误诊断', { exact: true }).click();
  await expect(page.getByText('provider_unavailable')).toBeVisible();

  const after = await documentPaths(request);
  expect(after).toEqual(before);

  // And the transcript must not pretend there is something to review: no artifact card,
  // no apply control, while the failure itself stays visible.
  await expect(page.locator('[data-artifact]')).toHaveCount(0);
  await expect(page.getByTestId('draft-review-trigger')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /应用|保存修订/ })).toHaveCount(0);
  await expect(page.getByTestId('turn-outcome-card').getByText('失败', { exact: true })).toBeVisible();

  const listed = await (
    await request.get(`/api/agent/sessions/${session.id}/artifacts?project_id=${project}`)
  ).json();
  expect(listed.artifacts).toEqual([]);
});

test.describe('在右栏审阅一次成功回答生成的草稿', () => {
  /**
   * 这一格以前是 `test.skip(true, 'no provider configured')`。那个理由已经过期了：
   * `agent-runtime.spec.ts` 就在浏览器门里起了一个隔离后端 + 本地桩 provider，
   * 并且真的跑出了成果卡 —— 也就是说「这里产不出成功的回合」不再成立。桩回答不是
   * 真实 Provider 可用性那一格（那格仍归 `p10_provider_canary.py`，没有授权就不跑），
   * 它测的是作者看得见的那一段：预览 → 应用 → 正文真的换了，而且只写一次。
   */
  const STUB_PORT = 4621;
  const BACKEND_PORT = 4632;
  const ANSWER = '门轴响了一声，她没有回头。';
  const ORIGINAL = '# 第三章\n\n塔上的灯每六秒扫过一次。\n她数到第三下就听见了脚步声。\n';
  const PASSAGE = '她数到第三下就听见了脚步声。';

  const repoRoot = join(process.cwd(), '..');
  let stub: ChildProcess;
  let backend: IsolatedBackend;
  let scoped = '';

  test.use({ actionTimeout: 15_000 });

  test.beforeAll(async () => {
    backend = await startIsolatedBackend(BACKEND_PORT);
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
    scoped = (await (await backend.api.get('/api/config')).json()).story.projectId;
    const configured = await backend.api.put(`/api/story/model-settings?project_id=${scoped}`, {
      data: {
        provider: 'openai',
        base_url: `http://127.0.0.1:${STUB_PORT}/v1`,
        model: 'stub-writer',
        api_key: 'sk-artifact-canary',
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
    const response = await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${scoped}`);
    expect(response.status()).toBe(200);
    return String((await response.json()).content ?? '');
  }

  test('主对话只留草稿入口，右栏对照后写入一次，窄屏能重开修改记录', async ({ page }, info) => {
    test.setTimeout(180_000);
    const stamp = test.info().testId.replace(/[^A-Za-z0-9]/g, '').slice(-8);
    const path = `成果应用${stamp}.md`;
    const seeded = await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${scoped}`, {
      data: { content: ORIGINAL, if_absent: true, operation_id: `af-seed-${stamp}` },
    });
    expect(seeded.status()).toBe(200);

    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(`${backend.origin}/`);
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
    const row = page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`);
    await page.getByRole('button', { name: '刷新', exact: true }).click();
    await expect(row).toBeVisible();
    await row.click();
    const returnToTask = page.getByRole('button', { name: '返回任务', exact: true });
    if (await returnToTask.isVisible().catch(() => false)) {
      await returnToTask.click();
    }
    await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();

    await page.locator('.cm-line', { hasText: PASSAGE }).click();
    await page.keyboard.press('Home');
    await page.keyboard.down('Shift');
    await page.keyboard.press('End');
    await page.keyboard.up('Shift');
    await page.getByTestId('bubble-quote-selection').click();
    await expect(page.getByTestId('composer-quoted-passage')).toBeVisible();
    await page.getByRole('complementary', { name: '项目与创作任务' }).getByRole('button', { name: /新建(对话|创作任务|任务)/ }).click();
    await expect(page.getByRole('button', { name: '正在创建对话' })).toHaveCount(0);
    await expect(page.getByRole('textbox', { name: '创作要求' })).toBeEditable({ timeout: 30_000 });
    await chooseWorkflow(page, '局部重写');
    await page.getByLabel('创作要求').fill('把这一句改得更有声音。');
    const sent = page.waitForRequest(
      (req) => req.method() === 'POST' && /\/api\/agent\/sessions\/[^/]+\/messages$/.test(new URL(req.url()).pathname),
    );
    await page.getByRole('button', { name: '发送', exact: true }).click();
    const session = new URL((await sent).url()).pathname.split('/')[4];

    const timeline = page.locator('ol[aria-label="任务记录"]');
    const trigger = timeline.getByTestId('draft-review-trigger');
    const dock = page.getByTestId('docked-draft');
    const card = dock.locator('[data-artifact]');
    await expect(trigger).toBeVisible({ timeout: 60_000 });
    await expect(trigger).toHaveRole('button');
    await expect(dock).toBeHidden();
    await expect(timeline.getByTestId('artifact-apply')).toHaveCount(0);
    await expect(timeline.getByTestId('artifact-diff')).toHaveCount(0);
    await expect(trigger).not.toContainText(ANSWER);

    // 「staged」这个词在这门里必须是真的：预览之前、应用之前，正文一个字都不许动。
    expect(await noteText(path)).toBe(ORIGINAL);
    await trigger.press('Enter');
    const diff = card.getByTestId('artifact-diff');
    await expect(diff).toBeVisible({ timeout: 20_000 });
    await expect(diff).toContainText(PASSAGE);
    await expect(diff).toContainText(ANSWER);
    await expect(timeline.getByTestId('artifact-diff')).toHaveCount(0);
    expect(await noteText(path)).toBe(ORIGINAL);
    await page.screenshot({ path: info.outputPath('draft-review-1600.png'), animations: 'disabled' });

    await card.getByTestId('artifact-apply').click();
    const receipt = card.getByTestId('artifact-applied-result');
    await expect(receipt).toBeVisible({ timeout: 30_000 });
    await expect(trigger).toContainText('已应用');
    await expect(timeline.getByTestId('artifact-applied-result')).toHaveCount(0);
    await expect(timeline).not.toContainText('修改记录');
    await expect(timeline).not.toContainText('操作编号');
    const applied = await noteText(path);
    expect(applied).toContain(ANSWER);
    expect(applied.split(ANSWER).length - 1).toBe(1);
    // 应用之后这张卡不再给第二次写的机会；服务端那一侧也要顶得住一次带错版本的硬重放
    await expect(card.getByTestId('artifact-apply')).toHaveCount(0);
    const artifactId = (await card.getAttribute('data-artifact')) ?? '';
    await dock.getByRole('button', { name: '收起正文对照' }).click();
    await expect(dock).toBeHidden();
    await page.getByRole('button', { name: '收起文稿工作区', exact: true }).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await trigger.click();
    await expect(dock).toBeVisible();
    await expect(page.getByRole('textbox', { name: '创作要求' })).toBeHidden();
    await expect(card).toHaveAttribute('data-artifact', artifactId);
    await receipt.getByText('修改记录', { exact: true }).click();
    await expect(receipt.getByText(/操作编号/)).toBeVisible();
    await expect(card.getByTestId('artifact-apply')).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: info.outputPath('draft-receipt-390.png'), animations: 'disabled' });
    await dock.getByRole('button', { name: '收起正文对照' }).click();
    await expect(trigger).toBeVisible();
    await expect(timeline.getByTestId('artifact-applied-result')).toHaveCount(0);
    expect(await noteText(path)).toBe(applied);

    const replay = await backend.api.post(
      `/api/agent/sessions/${session}/artifacts/${artifactId}/apply?project_id=${scoped}`,
      { data: { artifact_version: 99, request_id: `replay-${stamp}` } },
    );
    expect(replay.status()).toBeLessThan(500);
    expect(await noteText(path)).toBe(applied);
  });
});
