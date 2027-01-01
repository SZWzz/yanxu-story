import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { openStoryPanel } from './story-navigation';

test('采用资料后回执中断，重开只查原操作并保留作者后来手改的内容', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const query = '?project_id=' + encodeURIComponent(project);
  const name = '渡口的报时人';
  const created = await request.post('/api/story/entities' + query, {
    data: { kind: 'character', name, summary: '旧简介' },
  });
  expect(created.ok(), await created.text()).toBe(true);
  const entity = await created.json();
  const entityPath = '/api/story/entities/' + entity.id + query;
  const staged = await request.post('/api/story/proposals' + query, {
    data: {
      kind: 'material_update',
      payload: {
        entity_id: entity.id, expected_revision_id: entity.revision_id,
        changes: { name: '没有勾选的新名字', summary: '渡口守夜人' }, reason: '核对简介',
      },
      source_revision: entity.revision_id,
    },
  });
  expect(staged.ok(), await staged.text()).toBe(true);
  const proposal = await staged.json();
  const writes: string[] = [];
  page.on('request', (req) => {
    if (req.method() !== 'GET' && req.url().includes('/api/story/materials/candidates/')) {
      writes.push(req.url());
    }
  });
  const readOperations: string[] = [];
  let operation = '';
  await page.route('**/api/story/materials/candidates/*/apply?*', async (route) => {
    const body = route.request().postDataJSON();
    operation = body.operation_id;
    expect(body.selected_paths).toEqual(['summary']);
    const answer = await route.fetch();
    expect(answer.ok(), await answer.text()).toBe(true);
    await route.fulfill({ status: 502, json: { detail: 'reply interrupted' } });
  });
  page.on('request', (req) => {
    if (req.method() === 'GET' && req.url().includes('/materials/operations/')) {
      readOperations.push(decodeURIComponent(new URL(req.url()).pathname.split('/').at(-1)!));
    }
  });

  async function openDetail() {
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await openStoryPanel(page);
    await page.locator('[data-material-row]').getByRole('treeitem', { name, exact: true }).first().click();
    await expect(page.getByTestId('story-entity-detail')).toBeVisible();
  }

  await openDetail();
  const section = page.getByTestId('material-candidates');
  await section.getByText('名称', { exact: true }).click();
  await section.getByRole('button', { name: '采用所选' }).click();
  await expect(section.getByRole('alert')).toContainText('结果未知');
  expect(operation).toBeTruthy();
  const saved = await (await request.get(entityPath)).json();
  expect(saved).toMatchObject({ name, summary: '渡口守夜人' });
  const edited = await request.patch(entityPath, {
    data: { expected_revision_id: saved.revision_id, summary: '后来手改的简介' },
  });
  expect(edited.ok(), await edited.text()).toBe(true);

  await openDetail();
  await expect(section.getByRole('button', { name: '采用所选' })).toHaveCount(0);
  await section.getByRole('button', { name: '核对最新资料' }).click();
  await expect(section.getByRole('status')).toContainText('已核对');
  await expect(page.getByTestId('story-entity-detail')).toContainText('后来手改的简介');
  expect(readOperations).toEqual([operation]);
  expect(writes).toHaveLength(1);
  const commits = await (await request.get('/api/story/commits' + query + '&limit=200')).json();
  expect(commits.commits.filter((row: { message: string }) => row.message.includes(proposal.id))).toHaveLength(1);
  expect(await (await request.get(entityPath)).json()).toMatchObject({ name, summary: '后来手改的简介' });
});

test('复制作者自定义资料时中断回执，重开核对只得到一个同类型副本', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const query = '?project_id=' + encodeURIComponent(project);
  const base = '/api/story/materials/';
  const madeType = await request.post(base + 'types' + query, {
    data: { label: '渡口备忘', base_kind: 'character' },
  });
  expect(madeType.ok(), await madeType.text()).toBe(true);
  const type = await madeType.json();
  const name = '送信人';
  const copyName = '送信人的另一版';
  const created = await request.post(base + query, {
    data: { name, type_id: type.id, summary: '只写在自己的手册里' },
  });
  expect(created.ok(), await created.text()).toBe(true);
  const entry = await created.json();
  expect(entry.model_policy).toBe('author_only');
  const writes: string[] = [];
  await page.route('**/api/story/materials/*/copy?*', async (route) => {
    writes.push(route.request().postDataJSON().operation_id);
    const result = await route.fetch();
    expect(result.ok(), await result.text()).toBe(true);
    await route.fulfill({ status: 503, json: { detail: 'interrupted' } });
  });
  const dialog = page.getByRole('dialog', { name: '复制资料' });
  async function openCopy() {
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await openStoryPanel(page);
    const source = page.locator('[data-material-row]').filter({
      has: page.getByRole('treeitem', { name, exact: true }),
    });
    await source.first().getByRole('button', { name: /更多操作/ }).click();
    await page.getByRole('menuitem', { name: '复制资料' }).click();
    await expect(dialog).toBeVisible();
  }
  await openCopy();
  await dialog.getByRole('textbox', { name: '新名字', exact: true }).fill(copyName);
  await dialog.getByRole('button', { name: '预览复制' }).click();
  await dialog.getByRole('button', { name: '确认复制' }).click();
  await expect(dialog.getByRole('alert')).toContainText('结果未知');
  await expect(dialog.getByRole('button', { name: '确认复制' })).toBeDisabled();
  await openCopy();
  await expect(dialog.getByRole('button', { name: '预览复制' })).toBeDisabled();
  await dialog.getByRole('button', { name: '核对复制结果' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId('story-entity-detail')).toContainText(copyName);
  const list = await (await request.get(base + query + '&q=' + encodeURIComponent(copyName))).json();
  expect(list.items).toHaveLength(1);
  expect(list.items[0]).toMatchObject({ type_id: type.id, name: copyName, summary: '只写在自己的手册里' });
  expect(writes).toHaveLength(1);
});
