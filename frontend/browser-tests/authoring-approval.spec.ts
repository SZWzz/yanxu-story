import { expect, test } from '@playwright/test';
import type { ChildProcess } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { startIsolatedBackend, startStubProvider, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

const PORT = 4679;
const STUB_PORT = 4680;
const title = '核对文稿差异';
const path = '章节/差异验收.md';
const original = '旧正文：她还没有决定。\n';
const proposed = '新正文：她决定留在灯塔。\n';
let backend: IsolatedBackend;
let stub: ChildProcess;
let project = '';
test.use({ actionTimeout: 15000 });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(PORT);
  const plan = join(tmpdir(), `authoring-approval-${process.pid}.json`);
  writeFileSync(plan, JSON.stringify([
    [{ id: 'discover-workspace-write', function: { name: 'request_tool_capabilities', arguments: { groups: ['workspace.write'] } } }],
    [{ id: 'preview-write-1', function: { name: 'write_file', arguments: { path, content: proposed, mode: 'replace', expected_hash: createHash('sha256').update(original).digest('hex') } } }],
  ]), 'utf-8');
  stub = startStubProvider(join(process.cwd(), '..'), STUB_PORT, '已结束这次修改请求。', 0, plan);
  await expect.poll(async () => { try { return (await backend.api.get(`http://127.0.0.1:${STUB_PORT}/v1/models`)).status(); } catch { return 0; } }, { timeout: 30000 }).toBe(200);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  expect((await backend.api.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, { data: { content: original, if_absent: true, operation_id: 'seed-review-source' } })).ok()).toBe(true);
  expect((await backend.api.put(`/api/story/model-settings?project_id=${project}`, { data: { provider: 'openai', base_url: `http://127.0.0.1:${STUB_PORT}/v1`, model: 'stub-writer', api_key: 'sk-local-test', timeout_seconds: 30 } })).ok()).toBe(true);
});
test.afterAll(async () => { stub?.kill('SIGTERM'); await backend?.stop(); });

test('真实文件审批：先核对服务端diff、技术详情折叠，拒绝前后原稿不变', async ({ page }, info) => {
  test.setTimeout(120000);
  expect((await backend.api.post(`/api/agent/sessions?project_id=${project}`, { data: { title, authorization_mode: 'ask' } })).ok()).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(backend.origin);
  // 外壳就绪之前侧栏还没渲染，`fillSidebarSearch` 会等一个不存在的 searchbox 直到超时。
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await fillSidebarSearch(page, title);
  await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
  await page.getByRole('textbox', { name: '创作要求' }).fill('替换这份测试文稿，先让我核对差异。');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByTestId('interaction-detail')).toBeVisible({ timeout: 60000 });
  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    const expandSidebar = page.getByRole('button', { name: '展开任务侧栏', exact: true });
    if (await expandSidebar.isVisible()) await expandSidebar.click();
    await fillSidebarSearch(page, title);
    await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByTestId('sidebar-task-select').click();
    const detail = page.getByTestId('interaction-detail');
    await expect(detail.getByRole('region', { name: '变更摘要' })).toBeVisible();
    const technical = detail.getByText('技术详情').locator('..');
    await expect(technical).not.toHaveAttribute('open', '');
    await expect(detail.getByText('write_file', { exact: true })).not.toBeVisible();
    await detail.getByText('查看正文差异', { exact: true }).click();
    const diff = detail.getByRole('list', { name: '正文差异预览' });
    await expect(diff).toContainText(original.trim());
    await expect(diff).toContainText(proposed.trim());
    await expect(detail.getByRole('button', { name: '批准', exact: true })).toBeInViewport();
    const approval = await detail.boundingBox();
    const composer = await page.getByTestId('composer').boundingBox();
    if (!approval || !composer) throw new Error('审批与输入框应同时可见');
    expect(approval.y + approval.height, `${width}px 下审批不能遮挡输入框`).toBeLessThanOrEqual(composer.y);
    await page.mouse.move(2, 2);
    await page.screenshot({ path: info.outputPath(`approval-review-${theme}-${width}.png`), animations: 'disabled' });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  }
  const read = async () => (await (await backend.api.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`)).json()).content;
  expect(await read()).toBe(original);
  await page.getByTestId('interaction-detail').getByRole('button', { name: '拒绝', exact: true }).click();
  await expect(page.locator('[data-outcome="succeeded"]').first()).toBeVisible({ timeout: 60000 });
  expect(await read()).toBe(original);
});
