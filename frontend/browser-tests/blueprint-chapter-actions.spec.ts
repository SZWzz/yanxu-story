import { expect, test, type Page, type APIRequestContext } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

async function openBlueprint(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '蓝图', exact: true }).first().click();
  await expect(page.getByRole('heading', { name: '全书大纲', exact: true })).toBeVisible();
}
async function createChapter(request: APIRequestContext, title: string) {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const response = await request.post(`/api/story/chapters?project_id=${project}`, { data: { title, note_path: `章节/${title}.md`, content: '正文与蓝图历史需要保留。', status: 'drafting' } });
  expect(response.status()).toBe(200);
  return { project, chapter: await response.json() };
}

test('章节三点菜单、取消与回收恢复，桌面窄屏都可操作', async ({ page, request }, info) => {
  const title = '章节菜单回收验证';
  const { project, chapter } = await createChapter(request, title);
  await page.setViewportSize({ width: 1149, height: 1141 });
  await openBlueprint(page);
  const workspace = page.getByTestId('blueprint-workspace');
  await workspace.getByRole('button', { name: title, exact: true }).click();
  const before = await (await request.get(`/api/story/blueprints/current?scope_key=chapter:${chapter.id}&project_id=${project}`)).json();
  const more = page.getByRole('button', { name: `${title}的更多操作` });
  await more.click();
  await expect(page.getByRole('menuitem', { name: '打开正文' })).toBeFocused();
  await page.screenshot({ path: info.outputPath('blueprint-chapter-menu.png') });
  await page.getByRole('menu').press('ArrowDown');
  await expect(page.getByRole('menuitem', { name: '删除章节' })).toBeFocused();
  await page.getByRole('menu').press('Escape');
  await expect(more).toBeFocused();
  await more.click();
  await page.getByRole('menuitem', { name: '删除章节' }).click();
  const dialog = page.getByRole('alertdialog', { name: '删除章节？' });
  await expect(dialog).toContainText('蓝图和修订历史保留');
  await expect(dialog.getByRole('button', { name: '取消' })).toBeFocused();
  await dialog.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(more).toBeFocused();
  expect((await request.get(`/api/documents/trash?project_id=${project}`).then((r) => r.json())).entries).toHaveLength(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '章节目录', exact: true }).click();
  await more.click();
  const rect = (await page.getByRole('menu').boundingBox())!;
  expect(rect.x).toBeGreaterThanOrEqual(0);
  expect(rect.x + rect.width).toBeLessThanOrEqual(390);
  await page.getByRole('menuitem', { name: '删除章节' }).click();
  await expect(dialog.getByRole('button', { name: '确认删除章节' })).toBeEnabled();
  await page.screenshot({ path: info.outputPath('blueprint-chapter-delete-mobile.png') });
  await dialog.getByRole('button', { name: '确认删除章节' }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('heading', { name: '全书大纲', exact: true })).toBeVisible();
  await expect(workspace.getByRole('button', { name: title, exact: true })).toHaveCount(0);
  const trashed = (await (await request.get(`/api/documents/trash?project_id=${project}`)).json()).entries.find((row: { path: string }) => row.path === chapter.note_path);
  expect(trashed).toBeTruthy();
  const current = await (await request.get(`/api/story/blueprints/current?scope_key=chapter:${chapter.id}&project_id=${project}`)).json();
  expect(current).toEqual(before);
  expect((await request.get(`/api/story/chapters/${chapter.id}?project_id=${project}`)).status()).toBe(200);
  const restore = await request.post(`/api/documents/restore?project_id=${project}`, { data: { trash_id: trashed.trash_id, operation_id: 'menu-test-restore' } });
  expect(restore.status()).toBe(200);
  await page.setViewportSize({ width: 1149, height: 1141 });
  await openBlueprint(page);
  await expect(workspace.getByRole('button', { name: title, exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1149);
});

test('删除回执丢失时关闭再打开只核对原 operation，不重发删除', async ({ page, request }) => {
  const title = '删除回执丢失验证';
  await createChapter(request, title);
  await page.setViewportSize({ width: 1149, height: 1141 });
  await openBlueprint(page);
  let sends = 0;
  await page.route('**/api/documents/trash?**', async (route) => {
    if (route.request().method() !== 'POST') { await route.continue(); return; }
    sends += 1;
    const response = await route.fetch();
    expect(response.status()).toBe(200);
    await route.abort('failed');
  });
  const more = page.getByRole('button', { name: `${title}的更多操作` });
  await more.click(); await page.getByRole('menuitem', { name: '删除章节' }).click();
  const dialog = page.getByRole('alertdialog', { name: '删除章节？' });
  await expect(dialog.getByRole('button', { name: '确认删除章节' })).toBeEnabled();
  await dialog.getByRole('button', { name: '确认删除章节' }).click();
  await expect(dialog.getByRole('button', { name: '核对操作结果' })).toBeVisible();
  await dialog.getByRole('button', { name: '取消' }).click();
  await more.click(); await page.getByRole('menuitem', { name: '删除章节' }).click();
  await expect(dialog.getByRole('button', { name: '确认删除章节' })).toHaveCount(0);
  await dialog.getByRole('button', { name: '核对操作结果' }).click();
  await expect(dialog).not.toBeVisible();
  await expect(more).toHaveCount(0);
  expect(sends).toBe(1);
});

test('本章未保存蓝图与刷新后的恢复稿都阻止删除', async ({ page, request }) => {
  const title = '删除前作者稿保护';
  await createChapter(request, title);
  await page.setViewportSize({ width: 1149, height: 1141 });
  await openBlueprint(page);
  await page.getByRole('button', { name: title, exact: true }).click();
  await page.getByText('展开章纲', {exact:true}).click();
  await page.getByRole('textbox', { name: '本章目的' }).fill('不能丢失的本地作者稿');
  const more = page.getByRole('button', { name: `${title}的更多操作` });
  await more.click(); await page.getByRole('menuitem', { name: '删除章节' }).click();
  const dialog = page.getByRole('alertdialog', { name: '删除章节？' });
  await expect(dialog).toContainText('本章蓝图有未保存修改');
  await expect(dialog.getByRole('button', { name: '确认删除章节' })).toBeDisabled();
  await dialog.getByRole('button', { name: '取消' }).click();
  await page.waitForTimeout(1200);
  // 先回到全书大纲再刷新，使章节编辑器在重载后处于未挂载状态，验证未挂载时仍会读 IndexedDB 恢复稿拦截删除。
  await page.getByRole('button', { name: '全书大纲', exact: true }).click();
  await expect(page.getByRole('heading', { name: '全书大纲', exact: true })).toBeVisible();
  await openBlueprint(page);
  await expect(more).toBeVisible();
  await more.click(); await page.getByRole('menuitem', { name: '删除章节' }).click();
  await expect(dialog).toContainText('本章还有本地未保存稿');
  await expect(dialog.getByRole('button', { name: '确认删除章节' })).toBeDisabled();
  await dialog.getByRole('button', { name: '取消' }).click();
  await page.getByRole('button', { name: title, exact: true }).click();
  await page.getByText('展开章纲', {exact:true}).click();
  await expect(page.getByRole('textbox', { name: '本章目的' })).toHaveValue('不能丢失的本地作者稿');
});
