import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

/**
 * AM20 端到端：复制只带作者勾选的内容（真后端 + 真构建 + 真读回）。
 *
 * 源条目先挂上标签与扩展值：复制件要拿到简介与扩展值，但**不带**标签这类“旧身份”。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('复制资料：只带勾选的内容，标签不跟过来', async ({ page, request }) => {
  const sourceName = `复制源${stamp}`;
  const copyName = `复制件${stamp}`;

  const source = (await (
    await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind: 'character', name: sourceName, summary: '灯塔守望者' },
    })
  ).json()) as { id: string; revision_id: string };

  const field = (await (
    await request.post(`/api/story/materials/fields?project_id=${project}`, {
      data: { type_key: 'builtin:character', label: `出身${stamp}`, value_type: 'text' },
    })
  ).json()) as { id: string };
  const values = await (
    await request.get(`/api/story/materials/${source.id}/values?project_id=${project}`)
  ).json();
  const written = await request.patch(
    `/api/story/materials/${source.id}/values?project_id=${project}`,
    {
      data: {
        values: { [field.id]: '雾海' },
        expected_revision_id: (values as { revision_id: string }).revision_id,
      },
    },
  );
  expect(written.status(), await written.text()).toBe(200);

  const prefs = await (
    await request.get(`/api/story/materials/${source.id}/preferences?project_id=${project}`)
  ).json();
  const tagged = await request.patch(
    `/api/story/materials/${source.id}/preferences?project_id=${project}`,
    { data: { tags: ['旧身份'], expected_revision_id: (prefs as { revision_id: string }).revision_id } },
  );
  expect(tagged.status(), await tagged.text()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);

  await page
    .locator('[data-material-row]')
    .filter({ hasText: sourceName })
    .first()
    .getByRole('button', { name: `${sourceName}（人物）的更多操作` })
    .click();
  await page.getByRole('menuitem', { name: '复制资料' }).click();

  const dialog = page.getByRole('dialog', { name: '复制资料' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('textbox', { name: '新名字', exact: true }).fill(copyName);
  await dialog.getByRole('button', { name: '预览复制' }).click();
  await expect(dialog.getByTestId('material-copy-preview')).toContainText(`会复制成「${copyName}」`);
  await expect(dialog.getByTestId('material-copy-preview')).toContainText('扩展属性 1 项');
  await expect(dialog).toContainText('关系、认知、披露、来源、历史、重点与附件都不会复制');

  await dialog.getByRole('button', { name: '确认复制' }).click();
  // 复制成功后对话框收起、直接打开新资料：界面上的结果就是“新条目被打开”。
  await expect(page.getByTestId('story-entity-detail')).toContainText(copyName);

  // 服务端：新条目在、简介与扩展值跟着走、标签没跟过来。
  const listed = await (
    await request.get(
      `/api/story/materials/?project_id=${project}&limit=200&q=${encodeURIComponent(copyName)}`,
    )
  ).json();
  const copy = (
    listed.items as Array<{ id: string; name: string; summary: string }>
  ).find((row) => row.name === copyName);
  expect(copy, '复制件要出现在列表投影里').toBeTruthy();
  expect(copy?.summary).toBe('灯塔守望者');

  const copyValues = await (
    await request.get(`/api/story/materials/${copy?.id}/values?project_id=${project}`)
  ).json();
  expect((copyValues as { values: Record<string, unknown> }).values[field.id]).toBe('雾海');

  const copyPrefs = await (
    await request.get(`/api/story/materials/${copy?.id}/preferences?project_id=${project}`)
  ).json();
  expect((copyPrefs as { tags: string[] }).tags).toEqual([]);
});
