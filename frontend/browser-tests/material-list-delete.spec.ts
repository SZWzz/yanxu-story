import { expect, test, type APIRequestContext } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { openStoryPanel } from './story-navigation';
import { selectAndSwitchProject } from './project-switcher';

let project = '';
let projectName = '';
test.beforeEach(async ({ request, page }, info) => {
  await ensureExistingStoryWorkspace(request);
  project = `delete-ui-${Date.now()}-${info.testId.replace(/[^a-z0-9]/gi, '').slice(-8)}`;
  projectName = `删除验证 ${project}`;
  expect((await request.post('/api/story/projects', { data: { project_id: project, name: projectName } })).ok()).toBe(true);
  await page.goto('/');
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await selectAndSwitchProject(page, projectName);
  await expect(page.getByTestId('workspace-status')).toContainText(project);
});

async function createEntity(request: APIRequestContext, name: string) {
  const response = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '删除验证的原始简介' },
  });
  expect(response.status()).toBe(200);
  return await response.json() as { id: string; project_id: string };
}

test('列表删除先确认，取消不写入，确认后移除条目且正文保留', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const entity = await createEntity(request, '目录删除验证');
  const chapter = await request.post(`/api/story/chapters?project_id=${entity.project_id}`, {
    data: { title: '删除后保留的正文', note_path: '正文保留验证.md', content: '这段正文必须保留。' },
  });
  expect(chapter.status()).toBe(200);
  const chapterId = (await chapter.json()).id;
  await page.goto('/');
  await openStoryPanel(page);
  const row = page.locator(`[data-material-id="${entity.id}"]`);
  const more = row.getByRole('button', { name: /更多操作/ });
  await more.click();
  await page.getByRole('menuitem', { name: '删除资料', exact: true }).click();
  const dialog = page.getByRole('alertdialog', { name: '删除故事资料' });
  await expect(dialog).toContainText('目录删除验证');
  await expect(dialog).toContainText('章节正文和图片文件会保留');
  await dialog.getByRole('button', { name: '取消', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect((await request.get(`/api/story/entities/${entity.id}?project_id=${entity.project_id}`)).status()).toBe(200);
  await expect(more).toBeFocused();
  await more.press('Enter');
  await page.getByRole('menuitem', { name: '删除资料', exact: true }).click();
  await dialog.getByRole('button', { name: '确认删除', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(row).toHaveCount(0);
  expect((await request.get(`/api/story/entities/${entity.id}?project_id=${entity.project_id}`)).status()).toBe(404);
  const retained = await request.get(`/api/story/chapters/${chapterId}?project_id=${entity.project_id}`);
  expect(retained.status()).toBe(200);
  expect(await retained.text()).toContain('这段正文必须保留');
});

test('列表删除尊重未保存输入，删除其他条目不会关闭当前详情', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const first = await createEntity(request, '保留详情的人物');
  const second = await createEntity(request, '从列表删除的人物');
  await page.goto('/');
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: '保留详情的人物', exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '编辑资料', exact: true }).click();
  const summary = detail.getByRole('textbox', { name: '简介', exact: true });
  await summary.fill('需要保护的未保存输入');
  const more = page.locator(`[data-material-id="${second.id}"]`).getByRole('button', { name: /更多操作/ });
  await more.click();
  await page.getByRole('menuitem', { name: '删除资料', exact: true }).click();
  const leave = page.getByRole('alertdialog', { name: '还有未保存的输入' });
  await expect(leave).toBeVisible();
  await expect(page.getByRole('alertdialog', { name: '删除故事资料' })).toHaveCount(0);
  await leave.getByRole('button', { name: '取消', exact: true }).click();
  await expect(summary).toHaveValue('需要保护的未保存输入');
  expect((await request.get(`/api/story/entities/${second.id}?project_id=${second.project_id}`)).status()).toBe(200);
  await more.click();
  await page.getByRole('menuitem', { name: '删除资料', exact: true }).click();
  await leave.getByRole('button', { name: '放弃修改', exact: true }).click();
  const deletion = page.getByRole('alertdialog', { name: '删除故事资料' });
  await expect(deletion).toContainText('从列表删除的人物');
  await deletion.getByRole('button', { name: '确认删除', exact: true }).click();
  await expect(deletion).not.toBeVisible();
  await expect(page.locator(`[data-material-id="${second.id}"]`)).toHaveCount(0);
  await expect(detail.getByRole('heading', { name: '保留详情的人物', exact: true })).toBeVisible();
  expect((await request.get(`/api/story/entities/${first.id}?project_id=${first.project_id}`)).status()).toBe(200);
});

test('删除当前重点资料同时清理详情、重点与最近查看', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const name = '删除并清理快捷入口的人物';
  const entity = await createEntity(request, name);
  await page.goto('/');
  await openStoryPanel(page);
  const row = page.locator(`[data-material-id="${entity.id}"]`);
  await row.getByRole('button', { name: `将${name}设为重点`, exact: true }).click();
  await expect(page.getByTestId('material-highlights')).toContainText(name);
  await row.getByRole('treeitem', { name, exact: true }).click();
  await expect(page.getByTestId('story-entity-detail').getByRole('heading', { name, exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: `最近查看 ${name}`, exact: true })).toBeVisible();
  await row.getByRole('button', { name: /更多操作/ }).click();
  await page.getByRole('menuitem', { name: '删除资料', exact: true }).click();
  await page.getByRole('alertdialog', { name: '删除故事资料' }).getByRole('button', { name: '确认删除', exact: true }).click();
  await expect(row).toHaveCount(0);
  await expect(page.getByTestId('story-entity-detail')).toHaveCount(0);
  await expect(page.getByTestId('material-highlights')).toHaveCount(0);
  await expect(page.getByRole('button', { name: `最近查看 ${name}`, exact: true })).toHaveCount(0);
});
