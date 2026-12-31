import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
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
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('引用属性显示资料名称，目标改名后跟随，保存的引用 ID 不变', async ({ page, request }, testInfo) => {
  const ownerName = `引用账房${stamp}`;
  const targetName = `丹药铺${stamp}`;
  const ownerResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: ownerName },
  });
  const targetResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'place', name: targetName },
  });
  expect(ownerResponse.status()).toBe(200);
  expect(targetResponse.status()).toBe(200);
  const owner = await ownerResponse.json();
  const target = await targetResponse.json();
  const fieldResponse = await request.post(`/api/story/materials/fields?project_id=${project}`, {
    data: { type_key: 'builtin:character', label: `所属地点${stamp}`, value_type: 'reference' },
  });
  expect(fieldResponse.status()).toBe(200);
  const field = await fieldResponse.json();
  const valuesUrl = `/api/story/materials/${owner.id}/values?project_id=${project}`;
  const before = await (await request.get(valuesUrl)).json();
  const saved = await request.patch(valuesUrl, {
    data: { values: { [field.id]: target.id }, expected_revision_id: before.revision_id },
  });
  expect(saved.status(), await saved.text()).toBe(200);
  const written = await saved.json();

  const openOwner = async () => {
    await page.goto('/');
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await openStoryPanel(page);
    await page.getByRole('treeitem', { name: ownerName, exact: true }).click();
  };
  await openOwner();
  const value = page.getByTestId(`material-field-value-${field.id}`);
  await expect(value).toHaveText(targetName);
  await expect(value).not.toContainText(target.id);
  const afterRead = await (await request.get(valuesUrl)).json();
  expect(afterRead.values[field.id]).toBe(target.id);
  expect(afterRead.revision_id).toBe(written.revision_id);

  const renamed = await request.patch(`/api/story/entities/${target.id}?project_id=${project}`, {
    data: { name: `${targetName}新名`, expected_revision_id: target.revision_id },
  });
  expect(renamed.status(), await renamed.text()).toBe(200);
  await openOwner();
  await expect(value).toHaveText(`${targetName}新名`);
  expect((await (await request.get(valuesUrl)).json()).values[field.id]).toBe(target.id);
  await page.getByTestId('material-fields-section').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('reference-name.png') });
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

  await expect(page.getByRole('button', { name: '收起扩展属性' })).toHaveAttribute('aria-expanded', 'true');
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
