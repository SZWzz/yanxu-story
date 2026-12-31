import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { openStoryPanel } from './story-navigation';

/**
 * AM06 的第一条资料库端到端：真后端 + 真构建产物 + 真接口写回。
 *
 * 每一步的结论都能从服务端读回来，所以这里不断言“卡片看起来对”，
 * 而是断言 `…/preferences` 里那一行真的变了。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('设为重点后卡片出现、取消后卡片消失，服务端两回都记得', async ({ page, request }) => {
  const name = `重点资料${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '一线守望者' },
  });
  expect(created.status(), await created.text()).toBe(200);
  const entityId = (await created.json()).id as string;
  const preferencesUrl = `/api/story/materials/${entityId}/preferences?project_id=${project}`;

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();

  await page.getByRole('button', { name: `${name}（人物）的更多操作` }).click();
  await page.getByRole('menuitem', { name: '设为重点' }).click();

  const highlights = page.getByTestId('material-highlights');
  await expect(highlights).toBeVisible();
  await expect(highlights.getByRole('button', { name: `打开${name}` })).toBeVisible();
  await expect(page.getByTestId('material-notice')).toBeVisible();

  // 这一份 spec 与别的 spec 共用一个临时 vault：别的用例可能已经标过重点，
  // 所以这里断言的是“服务端真的记下了这个顺序”，不是“它一定是第 0 个”。
  const highlighted = await (await request.get(preferencesUrl)).json();
  expect(typeof highlighted.highlight_order).toBe('number');
  expect(highlighted.highlight_order).toBeGreaterThanOrEqual(0);

  await highlights.getByRole('button', { name: `取消${name}的重点` }).click();

  // 共享 vault：别处的重点还在，所以断言的是**这一条**的卡片消失，而不是整块消失。
  await expect(highlights.getByRole('button', { name: `打开${name}` })).toHaveCount(0);
  const cleared = await (await request.get(preferencesUrl)).json();
  expect(cleared.highlight_order).toBeNull();
});


test('勾成列表显示字段后，列表行显示那个扩展值（AM16 收尾）', async ({ page, request }) => {
  const name = `显示字段${stamp}`;
  const label = `灵根${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '一线守望者' },
  });
  expect(created.status(), await created.text()).toBe(200);
  const entity = await created.json();

  // 建字段 → 写值 → 勾成显示字段，全走真接口。
  const field = await request.post(`/api/story/materials/fields?project_id=${project}`, {
    data: { type_key: 'builtin:character', label, value_type: 'text' },
  });
  expect(field.status(), await field.text()).toBe(200);
  const fieldId = (await field.json()).id as string;

  const written = await request.patch(`/api/story/materials/${entity.id}/values?project_id=${project}`, {
    data: { values: { [fieldId]: '天风雷' }, expected_revision_id: entity.revision_id },
  });
  expect(written.status(), await written.text()).toBe(200);

  const listed = await (
    await request.get(`/api/story/materials/?project_id=${project}&limit=200`)
  ).json();
  const item = (listed.items as Array<{ id: string; preference_revision_id: string }>).find(
    (row) => row.id === entity.id,
  );
  expect(item, '新建的条目必须出现在列表投影里').toBeTruthy();
  const patched = await request.patch(
    `/api/story/materials/${entity.id}/preferences?project_id=${project}`,
    { data: { display_fields: [fieldId], expected_revision_id: item?.preference_revision_id } },
  );
  expect(patched.status(), await patched.text()).toBe(200);

  // 界面：这一行真的把那两个字段里的一个显示出来了。
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  const row = page.locator('[data-material-row]').filter({ hasText: name }).first();
  await expect(row).toBeVisible();
  await expect(row.getByTestId('material-row-display')).toHaveText(`${label}：天风雷`);
});
