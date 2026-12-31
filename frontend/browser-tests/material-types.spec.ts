import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { chooseProjectOption } from './heroui-interactions';
import { openStoryPanel } from './story-navigation';

/**
 * AM15 端到端：真后端 + 真构建产物。
 *
 * 断言的是**服务端读得回来的东西**（类型目录、条目的 type_id/kind、筛选后的列表），
 * 不是“卡片看起来对”。
 */

test.use({ viewport: { width: 1280, height: 900 } });

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 8);
});

test('建自定义类型、用它建条目、再按它筛选：服务端读回 type_id 与 kind', async ({ page, request }) => {
  const label = `种族${stamp}`;
  const name = `雾海族${stamp}`;

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);

  // 1) 类型管理器里只填名字建一个自定义类型。
  // 「类型管理」现在是页头「管理 ⌄」菜单里的一项（默认收起），先开菜单。
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();
  const manager = page.getByTestId('material-type-manager');
  await expect(manager).toBeVisible();
  await manager.getByRole('button', { name: '新建类型' }).click();
  await manager.getByRole('textbox', { name: '类型名称' }).fill(label);
  await manager.getByRole('button', { name: '保存类型' }).click();
  await expect(manager.getByText(label).first()).toBeVisible();

  const catalog = await (
    await request.get(`/api/story/materials/types?project_id=${project}`)
  ).json();
  const created = (catalog.types as Array<{ id: string; label: string; is_builtin: boolean }>).find(
    (row) => row.label === label,
  );
  expect(created?.is_builtin, '自定义类型不是内置类型').toBe(false);
  const typeId = created?.id as string;
  expect(typeId).toMatch(/^mtype_/);

  // 2) 用这个类型建一条资料（只填名字）。
  await manager.getByRole('button', { name: `用${label}新建资料` }).click();
  await manager.getByRole('textbox', { name: `用「${label}」新建资料` }).fill(name);
  await manager.getByRole('button', { name: '新建资料', exact: true }).click();
  await expect(page.getByTestId('story-entity-detail')).toContainText(name);

  // 服务端读回：条目存在、kind 是 base_kind、投影里的 type_id/type_label 是作者的类型。
  const listed = await (
    await request.get(`/api/story/materials/?project_id=${project}&limit=200`)
  ).json();
  const item = (
    listed.items as Array<{ id: string; kind: string; type_id: string; type_label: string; name: string }>
  ).find((row) => row.name === name);
  expect(item, '新建的条目要出现在列表投影里').toBeTruthy();
  expect(item?.type_id).toBe(typeId);
  expect(item?.type_label).toBe(label);
  expect(item?.kind).toBe('generic');

  // 3) 搜索 narrowed 到这一条，再按资料类型筛选：列表只剩它，组名是作者的类型名。
  await page.getByRole('button', { name: '返回资料库', exact: true }).click();
  const search = page.getByRole('textbox', { name: '搜索设定' });
  await expect(search).toBeVisible();
  await search.fill(name);

  await page.getByRole('navigation', { name: '资料类型' }).getByRole('button', { name: label, exact: true }).click();

  await expect(page.locator('[data-material-row]')).toHaveCount(1);
  await expect(page.locator('[data-material-row]').first()).toContainText(name);
  await expect(page.locator(`[data-material-group-header="${typeId}"]`)).toHaveCount(1);
});


test('给类型挑图标与颜色：列表行画出来，服务端投影也带着', async ({ page, request }) => {
  const label = `标记类型${stamp}`;
  const name = `标记条目${stamp}`;

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();
  const manager = page.getByTestId('material-type-manager');
  await manager.getByRole('button', { name: '新建类型' }).click();
  await manager.getByRole('textbox', { name: '类型名称' }).fill(label);
  await manager.getByRole('button', { name: '保存类型' }).click();
  await expect(manager.getByText(label).first()).toBeVisible();

  // 在“改名”里挑图标与颜色（新建时服务端给 null，之后就挑）。
  await manager.getByRole('button', { name: `改名${label}` }).click();
  const iconTrigger = manager.getByRole('button', { name: /类型图标/ });
  await chooseProjectOption(page, iconTrigger, '重点');
  await expect(iconTrigger).toBeFocused();
  await chooseProjectOption(page, manager.getByRole('button', { name: /类型颜色/ }), '强调色');
  await manager.getByRole('button', { name: '保存类型' }).click();

  await expect
    .poll(async () => {
      const catalog = (await (
        await request.get(`/api/story/materials/types?project_id=${project}`)
      ).json()) as { types: Array<{ label: string; icon: string | null; color_token: string | null }> };
      const row = catalog.types.find((entry) => entry.label === label);
      return { icon: row?.icon, color: row?.color_token };
    })
    .toEqual({ icon: 'star', color: 'accent' });

  await page.getByRole('dialog').getByRole('button', { name: '关闭' }).click();
  await expect(page.getByRole('button', { name: '管理', exact: true })).toBeFocused();
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();

  // 用它建条目：列表行要画出图标与颜色。
  await manager.getByRole('button', { name: `用${label}新建资料` }).click();
  await manager.getByRole('textbox', { name: `用「${label}」新建资料` }).fill(name);
  await manager.getByRole('button', { name: '新建资料', exact: true }).click();

  // 列表来自实体读面：先用搜索把这一条 narrow 进来（顺带刷新列表）。
  const search = page.getByRole('textbox', { name: '搜索设定' });
  await expect(search).toBeVisible();
  await search.fill(name);
  // 按类型筛一下：行改由服务端筛过的投影来画（也就是作者真正会走的路径）。
  await page.getByRole('button', { name: '返回资料库', exact: true }).click();
  await page.getByRole('navigation', { name: '资料类型' }).getByRole('button', { name: label, exact: true }).click();

  const row = page.locator('[data-material-row]').filter({ hasText: name }).first();
  await expect(row).toBeVisible();
  await expect(row.locator('[data-material-icon="star"]')).toHaveCount(1);
  await expect(row.locator('[data-material-color="accent"]')).toHaveCount(1);

  const listed = await (
    await request.get(
      `/api/story/materials/?project_id=${project}&limit=200&q=${encodeURIComponent(name)}`,
    )
  ).json();
  const item = (listed.items as Array<{ name: string; icon: string | null; color_token: string | null }>).find(
    (entry) => entry.name === name,
  );
  expect(item?.icon).toBe('star');
  expect(item?.color_token).toBe('accent');
});

test('D 阶段全链路：建类型→条目→数字0与文本→改名→模板两次→关联→停用→重开都为真', async ({ page, request }) => {
  // 这条链路串了十个读回断言，给它更宽的时间预算。
  test.setTimeout(90_000);
  const typeLabel = `种族${stamp}`;
  const renamedTypeLabel = `${typeLabel}二`;
  const entryName = `雾海族${stamp}`;
  const objectName = `祭器${stamp}`;
  const numberLabel = `人口${stamp}`;
  const textLabel = `故乡${stamp}`;
  const templateFieldLabel = `图腾${stamp}`;
  const templateLabel = `种族模板${stamp}`;

  // 物件走 API：这条链路关心的是类型/字段/模板/停用，不是物件表单本身。
  const object = (await (
    await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind: 'object', name: objectName },
    })
  ).json()) as { id: string };

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);

  // 1) 只填名字建一个自定义类型。
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();
  const manager = page.getByTestId('material-type-manager');
  await manager.getByRole('button', { name: '新建类型' }).click();
  await manager.getByRole('textbox', { name: '类型名称' }).fill(typeLabel);
  await manager.getByRole('button', { name: '保存类型' }).click();
  await expect(manager.getByText(typeLabel).first()).toBeVisible();

  const catalog = (await (
    await request.get(`/api/story/materials/types?project_id=${project}`)
  ).json()) as { types: Array<{ id: string; label: string; is_builtin: boolean; active: boolean }> };
  const typeRow = catalog.types.find((row) => row.label === typeLabel);
  expect(typeRow?.is_builtin, '自定义类型不是内置类型').toBe(false);
  const typeId = typeRow?.id as string;

  // 2) 用这个类型建条目（真实读回 type_id 与 kind）。
  await manager.getByRole('button', { name: `用${typeLabel}新建资料` }).click();
  await manager.getByRole('textbox', { name: `用「${typeLabel}」新建资料` }).fill(entryName);
  await manager.getByRole('button', { name: '新建资料', exact: true }).click();
  await expect(page.getByTestId('story-entity-detail')).toContainText(entryName);

  const listed = (await (
    await request.get(`/api/story/materials/?project_id=${project}&limit=200`)
  ).json()) as { items: Array<{ id: string; kind: string; name: string; type_id: string }> };
  const entry = listed.items.find((row) => row.name === entryName);
  expect(entry?.type_id).toBe(typeId);
  expect(entry?.kind).toBe('generic');
  const entryId = entry?.id as string;

  // 3) 就地新建两个字段：数字（带单位，填 0）与短文本。
  const valuesUrl = `/api/story/materials/${entryId}/values?project_id=${project}`;
  const readSnapshot = async () =>
    (await (await request.get(valuesUrl)).json()) as {
      definitions: Array<{ id: string; label: string; value_type: string; config: Record<string, unknown> }>;
      values: Record<string, string | null>;
      revision_id: string;
    };

  const expandExt = page.getByRole('button', { name: '展开扩展属性' });
  const editExt = page.getByRole('button', { name: '编辑扩展属性' });
  await expect(expandExt.or(editExt)).toBeVisible();
  if (await expandExt.isVisible()) await expandExt.click();
  await expect(editExt).toBeVisible();
  await editExt.click();
  await page.getByRole('button', { name: '新建属性' }).click();
  await page.getByLabel('属性名').fill(numberLabel);
  await chooseProjectOption(page, page.getByRole('button', { name: /属性类型/ }), '数字');
  await page.getByLabel('单位').fill('万');
  await page.getByRole('button', { name: '加入类型' }).click();
  await page.getByLabel(numberLabel).fill('0');
  await page.getByRole('button', { name: '保存扩展属性' }).click();

  await expect
    .poll(async () => {
      const snapshot = await readSnapshot();
      const field = snapshot.definitions.find((row) => row.label === numberLabel);
      return {
        value: field ? snapshot.values[field.id] : null,
        unit: field?.config?.unit ?? null,
        kind: field?.value_type ?? null,
      };
    })
    .toEqual({ value: '0', unit: '万', kind: 'number' });

  await page.getByRole('button', { name: '编辑扩展属性' }).click();
  await page.getByRole('button', { name: '新建属性' }).click();
  await page.getByLabel('属性名').fill(textLabel);
  await chooseProjectOption(page, page.getByRole('button', { name: /属性类型/ }), '短文本');
  await page.getByRole('button', { name: '加入类型' }).click();
  await page.getByLabel(textLabel).fill('海雾');
  await page.getByRole('button', { name: '保存扩展属性' }).click();

  // 4) 给这个类型建一个模板，模板里放一个**还没绑到条目上**的字段。
  const looseField = (await (
    await request.post(`/api/story/materials/fields?project_id=${project}`, {
      data: { type_key: typeId, label: templateFieldLabel, value_type: 'text' },
    })
  ).json()) as { id: string };
  const createdTemplate = await request.post(
    `/api/story/materials/templates?project_id=${project}`,
    { data: { type_key: typeId, label: templateLabel, field_ids: [looseField.id] } },
  );
  expect(createdTemplate.status(), await createdTemplate.text()).toBe(200);

  // 5) 改类型名：条目 ID、值都不该动。
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();
  await manager.getByRole('button', { name: `改名${typeLabel}` }).click();
  await manager.getByRole('textbox', { name: '类型名称' }).fill(renamedTypeLabel);
  await manager.getByRole('button', { name: '保存类型' }).click();
  await expect
    .poll(async () => {
      const fresh = (await (
        await request.get(`/api/story/materials/types?project_id=${project}`)
      ).json()) as { types: Array<{ id: string; label: string }> };
      return fresh.types.find((row) => row.id === typeId)?.label;
    })
    .toBe(renamedTypeLabel);

  const afterRename = await readSnapshot();
  const numberField = afterRename.definitions.find((row) => row.label === numberLabel);
  expect(afterRename.values[numberField?.id as string]).toBe('0');
  const entryAfterRename = (
    (await (await request.get(`/api/story/materials/?project_id=${project}&limit=200`)).json()) as {
      items: Array<{ id: string; name: string; type_id: string }>;
    }
  ).items.find((row) => row.id === entryId);
  expect(entryAfterRename?.type_id).toBe(typeId);
  await page.getByRole('dialog').getByRole('button', { name: '关闭' }).click();

  // 6) 应用模板两次：第一次补上那个字段，第二次不重复。
  const templateBlock = page.getByTestId('material-template-preview');
  await expect(templateBlock).toBeVisible();
  const applyTemplate = async () => {
    const templateSelect = templateBlock.getByRole('button', { name: /模板/ }).first();
    await chooseProjectOption(page, templateSelect, templateLabel);
    await expect(templateBlock).toContainText('个字段绑定');
    await templateBlock.getByRole('button', { name: '应用模板', exact: true }).click();
    await expect(templateBlock.getByRole('status')).toContainText('没有写任何值');
  };

  await applyTemplate();
  const boundIds = async () => {
    const snapshot = await readSnapshot();
    return snapshot.definitions
      .filter((row) => row.id === looseField.id)
      .map((row) => row.id);
  };
  await expect.poll(boundIds).toEqual([looseField.id]);
  // 模板应用不写值：那个字段在条目上仍是空的。
  expect((await readSnapshot()).values[looseField.id] ?? '').toBe('');

  await applyTemplate();
  expect((await readSnapshot()).definitions.filter((row) => row.id === looseField.id)).toHaveLength(1);
  expect((await readSnapshot()).values[numberField?.id as string]).toBe('0');

  // 7) 关联一个物件：改名/停用之后这条关联仍在。
  const related = await request.post(`/api/story/relationships?project_id=${project}`, {
    data: { source_entity_id: entryId, target_entity_id: object.id, relation_type: 'hostile_to' },
  });
  expect(related.status(), await related.text()).toBe(200);

  // 8) 停用类型：旧条目还能读能改，新建被拒。
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();
  await manager.getByRole('button', { name: `停用${renamedTypeLabel}` }).click();
  await expect
    .poll(async () => {
      // 停用之后目录默认不再返回这一行：要 include_inactive 才看得见。
      const fresh = (await (
        await request.get(
          `/api/story/materials/types?project_id=${project}&include_inactive=true`,
        )
      ).json()) as { types: Array<{ id: string; active: boolean }> };
      return fresh.types.find((row) => row.id === typeId)?.active;
    })
    .toBe(false);

  const refusedCreate = await request.post(`/api/story/materials/?project_id=${project}`, {
    data: { type_id: typeId, name: `不该建成${stamp}` },
  });
  expect(refusedCreate.status(), '停用类型不能再新建条目').not.toBe(200);

  // 9) 刷新重开：值、字段、关联都还在；Markdown 里也读得到。
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  const search = page.getByRole('textbox', { name: '搜索设定' });
  await expect(search).toBeVisible();
  await search.fill(entryName);
  await page.getByRole('treeitem', { name: entryName, exact: true }).click();
  const expandExtAgain = page.getByRole('button', { name: '展开扩展属性' });
  const collapseExtAgain = page.getByRole('button', { name: '收起扩展属性' });
  const editExtAgain = page.getByRole('button', { name: '编辑扩展属性' });
  await expect(expandExtAgain.or(collapseExtAgain).or(editExtAgain).first()).toBeVisible();
  if (await expandExtAgain.isVisible()) await expandExtAgain.click();
  await expect(collapseExtAgain.or(editExtAgain).first()).toBeVisible();
  await expect(page.getByTestId(`material-field-value-${numberField?.id}`)).toContainText('0');

  const reopened = await readSnapshot();
  expect(reopened.values[numberField?.id as string]).toBe('0');


  const relationships = (await (
    await request.get(`/api/story/relationships?project_id=${project}&limit=200`)
  ).json()) as { relationships: Array<{ source_entity_id: string; target_entity_id: string }> };
  expect(
    relationships.relationships.some(
      (row) => row.source_entity_id === entryId && row.target_entity_id === object.id,
    ),
  ).toBe(true);

  // 再存一次：文档的受管块在下一次写入时才会带上**改名后**的类型名（这是它的既有语义）。
  await page.getByRole('button', { name: '编辑扩展属性' }).click();
  await page.getByLabel(textLabel).fill('海雾二');
  await page.getByRole('button', { name: '保存扩展属性' }).click();
  await expect
    .poll(async () => {
      const snapshot = await readSnapshot();
      const field = snapshot.definitions.find((row) => row.label === textLabel);
      return field ? snapshot.values[field.id] : null;
    })
    .toBe('海雾二');

  const document = (await (
    await request.get(`/api/notes/${encodeURIComponent('自定义资料.md')}?project_id=${project}`)
  ).json()) as { content: string };
  // 这份文档记的是**条目 ID + 类型名 + 属性名/值**（不记条目名，那是实体表的事）。
  expect(document.content).toContain(entryId);
  expect(document.content).toContain(renamedTypeLabel);
  expect(document.content).toContain(textLabel);
  expect(document.content).toContain('海雾二');
});

test('类型管理在暗色窄屏下保持滚动区与关闭操作可见', async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));

  const labels = Array.from({ length: 20 }, (_, index) => `窄屏管理${stamp}${index}`);
  for (const label of labels) {
    const response = await request.post(`/api/story/materials/types?project_id=${project}`, {
      data: { label, base_kind: 'generic' },
    });
    expect(response.ok(), await response.text()).toBe(true);
  }

  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('button', { name: '管理', exact: true }).click();
  await page.getByRole('button', { name: '类型管理', exact: true }).click();

  const dialog = page.getByRole('dialog');
  const close = dialog.getByRole('button', { name: '关闭' });
  const body = dialog.locator('div.overflow-y-auto').first();
  await expect(dialog).toBeVisible();
  // The dialog frame mounts before its type list. Measure the populated scroll area.
  await expect(dialog.getByRole('button', { name: `改名${labels[labels.length - 1]}`, exact: true })).toBeVisible();
  await expect(close).toBeInViewport();
  await expect(page.locator('html')).toHaveClass(/dark/);

  const headingBounds = await dialog.getByRole('heading', { name: '类型管理', exact: true }).boundingBox();
  const closeBounds = await close.boundingBox();
  expect(headingBounds).not.toBeNull();
  expect(closeBounds).not.toBeNull();
  expect(Math.abs(
    (headingBounds!.y + headingBounds!.height / 2) - (closeBounds!.y + closeBounds!.height / 2),
  )).toBeLessThan(16);

  const bounds = await dialog.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);

  const scroll = await body.evaluate((element) => ({
    clientHeight: element.clientHeight,
    scrollHeight: element.scrollHeight,
  }));
  expect(scroll.scrollHeight).toBeGreaterThan(scroll.clientHeight);
  await page.screenshot({ path: testInfo.outputPath('material-manager-dark-narrow.png') });

  await body.evaluate((element) => { element.scrollTop = element.scrollHeight; });
  await expect(dialog.getByText(labels.at(-1) as string, { exact: true })).toBeInViewport();
  await expect(close).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('material-manager-dark-narrow-scrolled.png') });
});
