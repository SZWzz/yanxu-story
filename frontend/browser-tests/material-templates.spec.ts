import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { chooseProjectOption } from './heroui-interactions';
import { openStoryPanel } from './story-navigation';

/**
 * AM18 端到端：模板只补字段绑定、不写值（真后端 + 真构建 + 真读回）。
 *
 * 用 spec 自建的类型与模板，避免与并行 spec 共用 vault 时互相干扰。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('应用模板逐项取消：只补勾中的字段绑定，一个值都不写', async ({ page, request }) => {
  const label = `据点${stamp}`;
  const entryName = `北关${stamp}`;

  const type = (await (
    await request.post(`/api/story/materials/types?project_id=${project}`, {
      data: { label, base_kind: 'organization' },
    })
  ).json()) as { id: string };
  const firstField = (await (
    await request.post(`/api/story/materials/fields?project_id=${project}`, {
      data: { type_key: type.id, label: `粮草${stamp}`, value_type: 'text' },
    })
  ).json()) as { id: string };
  const secondField = (await (
    await request.post(`/api/story/materials/fields?project_id=${project}`, {
      data: { type_key: type.id, label: `水源${stamp}`, value_type: 'text' },
    })
  ).json()) as { id: string };
  const entry = (await (
    await request.post(`/api/story/materials/?project_id=${project}`, {
      data: { type_id: type.id, name: entryName, summary: '模板验收' },
    })
  ).json()) as { id: string };
  const template = (await (
    await request.post(`/api/story/materials/templates?project_id=${project}`, {
      data: { type_key: type.id, label: `据点模板${stamp}`, field_ids: [firstField.id, secondField.id] },
    })
  ).json()) as { id: string; revision_id: string };
  expect(template.revision_id).toBeTruthy();

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: entryName, exact: true }).click();
  const expandExt = page.getByRole('button', { name: '展开扩展属性' });
  const collapseExt = page.getByRole('button', { name: '收起扩展属性' });
  const editExt = page.getByRole('button', { name: '编辑扩展属性' });
  await expect(expandExt.or(collapseExt).or(editExt).first()).toBeVisible();
  if (await expandExt.isVisible()) await expandExt.click();
  await expect(collapseExt.or(editExt).first()).toBeVisible();

  const block = page.getByTestId('material-template-preview');
  await expect(block).toBeVisible();
  await chooseProjectOption(
    page,
    block.locator('button[data-slot="select-trigger"]'),
    `据点模板${stamp}`,
  );
  await expect(block).toContainText('会补上 2 个字段绑定');

  // 逐项取消：预览跟着选的那一版走。
  await block.getByText(`水源${stamp}`, { exact: true }).click();
  await expect(block).toContainText('会补上 1 个字段绑定');

  await block.getByRole('button', { name: '应用模板', exact: true }).click();

  await expect(block.getByRole('status')).toContainText('没有写任何值');

  // 服务端：勾中的绑上了、没勾的没有；一个值都没有被写。
  const after = await (
    await request.get(`/api/story/materials/${entry.id}/values?project_id=${project}`)
  ).json();
  const definitions = (after as { definitions: Array<{ id: string }> }).definitions.map((row) => row.id);
  expect(definitions).toContain(firstField.id);
  expect(definitions).not.toContain(secondField.id);
  const values = (after as { values: Record<string, unknown> }).values;
  expect(values[firstField.id] ?? '').toBe('');
});
