import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

/**
 * AM16 端到端：私有扩展字段提升为共享（真后端 + 真构建 + 真字段定义读回）。
 *
 * 断言的是服务端读得回来的东西：字段的 `is_private`、已填的值、以及“影响面”里的兄弟条目。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('私有字段提升为共享：先看影响面，再确认，原值不被复制', async ({ page, request }) => {
  const label = `势力${stamp}`;
  const ownerName = `私域${stamp}`;
  const siblingName = `隔壁${stamp}`;

  // 自建类型 + 两条条目：这样“影响面”只可能是这一条兄弟，不受并行 spec 的共享 vault 影响。
  const type = (await (
    await request.post(`/api/story/materials/types?project_id=${project}`, {
      data: { label, base_kind: 'organization' },
    })
  ).json()) as { id: string };
  const owner = (await (
    await request.post(`/api/story/materials/?project_id=${project}`, {
      data: { type_id: type.id, name: ownerName, summary: '发起提升的那一条' },
    })
  ).json()) as { id: string; revision_id: string };
  const sibling = (await (
    await request.post(`/api/story/materials/?project_id=${project}`, {
      data: { type_id: type.id, name: siblingName },
    })
  ).json()) as { id: string };

  const field = (await (
    await request.post(`/api/story/materials/fields?project_id=${project}`, {
      data: {
        type_key: type.id,
        label: `入口${stamp}`,
        value_type: 'text',
        owner_entity_id: owner.id,
      },
    })
  ).json()) as { id: string; is_private: boolean };
  expect(field.is_private).toBe(true);

  // 这一条先填上值：提升之后这个值必须还在。
  const values = await (
    await request.get(`/api/story/materials/${owner.id}/values?project_id=${project}`)
  ).json();
  const written = await request.patch(
    `/api/story/materials/${owner.id}/values?project_id=${project}`,
    {
      data: {
        values: { [field.id]: '北门' },
        expected_revision_id: (values as { revision_id: string }).revision_id,
      },
    },
  );
  expect(written.status(), await written.text()).toBe(200);

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: ownerName, exact: true }).click();

  await page.getByRole('button', { name: '展开扩展属性' }).click();
  await page.getByRole('button', { name: `提升入口${stamp}为共享字段` }).click();

  const block = page.getByTestId('material-field-promotion');
  await expect(block).toBeVisible();
  await expect(block).toContainText('另外 1 条资料会看到这个字段');
  await expect(block).toContainText('已填的值不会被复制');
  await expect(block).toContainText(siblingName);

  await block.getByRole('button', { name: '确认提升' }).click();

  // 服务端：字段不再私有、ID 没变、已填的值还在。
  await expect
    .poll(async () => {
      const rows = (await (
        await request.get(
          `/api/story/materials/fields?project_id=${project}&type_key=${type.id}`,
        )
      ).json()) as { fields: Array<{ id: string; is_private: boolean }> };
      return rows.fields.find((row) => row.id === field.id)?.is_private;
    })
    .toBe(false);

  const after = await (
    await request.get(`/api/story/materials/${owner.id}/values?project_id=${project}`)
  ).json();
  expect((after as { values: Record<string, unknown> }).values[field.id]).toBe('北门');

  // 兄弟条目看得到这个字段，但没有被复制到值。
  const siblingValues = await (
    await request.get(`/api/story/materials/${sibling.id}/values?project_id=${project}`)
  ).json();
  expect((siblingValues as { values: Record<string, unknown> }).values[field.id] ?? '').toBe('');
});
