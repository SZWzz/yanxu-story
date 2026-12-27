import { expect, test, type Locator, type Page } from '@playwright/test';
import { openAdvancedMaterialDetails, openStoryPanel, returnToMaterialLibrary, selectStoryFace } from './story-navigation';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T18 第 2 步下半：故事工作面打的是真后端与真构建产物。
 *
 * 这是 0.4.0 里第一条**不需要模型 provider** 就能真机贯通的正典写链路：设定登记走
 * `/api/story/*`，服务端把结构化行写进 `人物.md`，界面再把那份文档打开给作者看；
 * 历史面（T18「历史的工作面」，§10.1 链路的 Story Commit 一步）走
 * `/api/story/commits*`，差异与恢复都由服务端算。所以这里断言的每一件事都能从服务端
 * 读回来 —— 界面的说法不算证据。
 *
 * 一个共享 vault、多个用例：所有名称都带用例戳，读取也都带筛选条件，避免互相数行数。
 */

let project = '';
let stamp = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 10);
});

async function openStoryFace(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
}

/** 窄屏单栏才需要退回去；桌面两栏常驻时按名字找不到可见的返回按钮，这个 helper 就是空操作。 */
async function backToList(page: Page) {
  await returnToMaterialLibrary(page);
}

async function openNewEntityCard(page: Page) {
  await returnToMaterialLibrary(page);
  await page.getByRole('button', { name: '新建资料' }).click();
}

async function chooseProjectOption(
  page: Page,
  label: string,
  optionName: string | RegExp,
  scope: Page | Locator = page,
) {
  const candidates = scope.getByRole('button', { name: new RegExp(label) });
  let trigger: Locator | null = null;
  for (let index = 0; index < await candidates.count(); index += 1) {
    const candidate = candidates.nth(index);
    if (await candidate.getAttribute('aria-haspopup') === 'listbox') {
      trigger = candidate;
      break;
    }
  }
  if (!trigger) throw new Error(`找不到「${label}」的 HeroUI Select`);
  await expect(trigger).toBeEnabled();
  await trigger.click();
  await page.getByRole('listbox').getByRole('option', { name: optionName }).click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('.select__popover')).toHaveCount(0);
}

async function serverNote(request: import('@playwright/test').APIRequestContext, path: string) {
  const read = await request.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
  expect(read.status()).toBe(200);
  return ((await read.json()) as { content: string }).content;
}

async function searchStoryEntities(page: Page, query: string) {
  const input = page.getByRole('textbox', { name: '搜索设定' });
  if (!(await input.isVisible())) await page.getByRole('button', { name: '返回资料库' }).click();
  await expect(input).toBeVisible();
  await input.fill(query);
  await input.press('Enter');
}

test('服务端登记的设定在界面上能看到，并能跳到承载它的那份文档', async ({ page, request }) => {
  const name = `林九-${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '夜航船的引水人' },
  });
  expect(created.status()).toBe(200);
  const row = (await created.json()) as {
    id: string;
    document_sync?: { path?: string; changed?: boolean };
  };
  // 前提：服务端确实把它落进了作者可见的那份文档。
  expect(row.document_sync?.path).toBe('人物.md');
  expect(await serverNote(request, '人物.md')).toContain(name);

  await openStoryFace(page);
  const line = page.locator('[data-testid="story-entity-row"]', { hasText: name });
  await expect(line).toBeVisible();

  // 设计 204 的列表行只有名字与简介：来源文档在右边卡片的 ⋯ 里打开。
  await line.getByRole('treeitem').click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '更多' }).click();
  await detail.getByRole('menuitem', { name: '打开 人物.md' }).click();
  // 打开的是那份文档本身（标签上就是它的路径），不是又一个预览。
  await expect(page.getByRole('button', { name: '关闭 人物.md' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
});

test('从界面新登记一条设定：结构化索引与承载文档都要长出来', async ({ page, request }) => {
  const name = `乙示例-${stamp}`;
  await openStoryFace(page);
  await openNewEntityCard(page);

  await page.getByRole('textbox', { name: '名称' }).fill(name);
  await page.getByRole('textbox', { name: '简介' }).fill('船夫');
  await page.getByRole('button', { name: '创建资料' }).click();

  await expect(page.getByTestId('story-notice')).toContainText('人物.md');
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail).toContainText(name);
  await backToList(page);
  await searchStoryEntities(page, name);
  await expect(page.locator('[data-testid="story-entity-row"]', { hasText: name })).toBeVisible();

  // 服务端事实：结构化索引里有它，文档里也有它的块。
  const listing = (await (
    await request.get(`/api/story/entities?project_id=${project}&q=${encodeURIComponent(name)}&status=active`)
  ).json()) as { entities: { id: string; name: string }[] };
  expect(listing.entities.map((item) => item.name)).toContain(name);
  const note = await serverNote(request, '人物.md');
  expect(note).toContain(name);
  expect(note).toContain('<!-- storyide:entity:');
});

test('资料卡可以编辑名称和简介，取消不写入，保存更新结构化记录与 marker 文档', async ({ page, request }) => {
  const name = `可编辑人物-${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '旧简介' },
  });
  expect(created.status()).toBe(200);
  const original = (await created.json()) as { id: string; revision_id: string };

  await openStoryFace(page);
  await page.getByRole('treeitem', { name }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail).toContainText('旧简介');

  let patchCount = 0;
  page.on('request', (requestEvent) => {
    if (requestEvent.method() === 'PATCH' && requestEvent.url().includes(`/entities/${original.id}`)) {
      patchCount += 1;
    }
  });
  await detail.getByRole('button', { name: '编辑资料' }).click();
  await detail.getByRole('textbox', { name: '简介' }).fill('临时草稿');
  await detail.getByRole('button', { name: '取消编辑' }).click();
  expect(patchCount).toBe(0);
  await expect(detail).toContainText('旧简介');

  await detail.getByRole('button', { name: '编辑资料' }).click();
  await detail.getByRole('textbox', { name: '名称' }).fill(`${name}-修订`);
  await detail.getByRole('textbox', { name: '简介' }).fill('更新后的简介');
  await detail.getByRole('button', { name: '保存资料' }).click();
  await expect(detail).toContainText('更新后的简介');
  await expect(
    page.getByTestId('story-notice').filter({ hasText: '人物.md' }),
  ).toContainText('人物.md');
  expect(patchCount).toBe(1);

  await backToList(page);
  await searchStoryEntities(page, `${name}-修订`);
  await page.getByRole('treeitem', { name: `${name}-修订` }).click();
  await expect(page.getByTestId('story-entity-detail')).toContainText('更新后的简介');

  const saved = (await (await request.get(`/api/story/entities/${original.id}?project_id=${project}`)).json()) as {
    name: string;
    summary: string;
    revision_id: string;
  };
  expect(saved.name).toBe(`${name}-修订`);
  expect(saved.summary).toBe('更新后的简介');
  expect(saved.revision_id).not.toBe(original.revision_id);
  const note = await serverNote(request, '人物.md');
  expect(note).toContain(`${name}-修订`);
  expect(note).toContain('更新后的简介');
  expect(note).not.toContain('旧简介');
});

test('资料版本冲突会重读当前版本并保留草稿，未编辑字段跟随服务器新值', async ({ page, request }) => {
  const name = `冲突资料-${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '原简介' },
  });
  expect(created.status()).toBe(200);
  const original = (await created.json()) as { id: string; revision_id: string };

  await openStoryFace(page);
  await page.getByRole('treeitem', { name }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '编辑资料' }).click();
  await detail.getByRole('textbox', { name: '简介' }).fill('作者保留的摘要草稿');

  const concurrent = await request.patch(`/api/story/entities/${original.id}?project_id=${project}`, {
    data: { name: `${name}-并发更新`, summary: '服务器最新摘要', expected_revision_id: original.revision_id },
  });
  expect(concurrent.status()).toBe(200);

  await detail.getByRole('button', { name: '保存资料' }).click();
  await detail.getByRole('button', { name: '读取服务器最新版' }).click();
  await expect(detail).toContainText('服务器最新版：服务器最新摘要');
  await detail.getByRole('button', { name: '保留草稿并基于最新版继续' }).click();
  await expect(detail.getByRole('textbox', { name: '名称' })).toHaveValue(`${name}-并发更新`);
  await detail.getByRole('button', { name: '保存资料' }).click();

  await expect(detail).toContainText('作者保留的摘要草稿');
  const saved = (await (await request.get(`/api/story/entities/${original.id}?project_id=${project}`)).json()) as {
    name: string;
    summary: string;
  };
  expect(saved.name).toBe(`${name}-并发更新`);
  expect(saved.summary).toBe('作者保留的摘要草稿');
  const note = await serverNote(request, '人物.md');
  expect(note).toContain(`${name}-并发更新`);
  expect(note).toContain('作者保留的摘要草稿');
});

test('组织、世界规则、物件与术语可创建并编辑各自简介', async ({ page, request }) => {
  const examples = [
    {
      kind: 'organization', label: '简介', name: `组织-${stamp}`,
      summary: '组织宗旨：互通航道。', updated: '组织宗旨：保护夜航者。',
    },
    {
      kind: 'world_rule', label: '简介', name: `规则-${stamp}`,
      summary: '适用范围：旧港。限制：退潮时。例外：灯塔熄灭。',
      updated: '适用范围：整座海湾。限制：日出前。例外：作者明确豁免。',
    },
    {
      kind: 'object', label: '简介', name: `物件-${stamp}`,
      summary: '用途：雾夜引航。归属：港务会。', updated: '用途：雾夜引航。归属：守塔人。',
    },
    {
      kind: 'term', label: '简介', name: `术语-${stamp}`,
      summary: '含义：航线通行费。适用范围：内湾。', updated: '含义：以记忆缴纳的通行费。适用范围：旧航道。',
    },
  ];

  await openStoryFace(page);
  for (const item of examples) {
    await openNewEntityCard(page);
    const form = page.getByRole('form', { name: '新建资料表单' });
    const kindLabels: Record<string, string> = {
      organization: '组织', world_rule: '世界规则', object: '物件', term: '术语',
    };
    await chooseProjectOption(page, '资料类型', kindLabels[item.kind], form);
    await expect(form).toContainText(item.label);
    if (item.kind === 'world_rule') {
      await expect(form).toContainText('先用一段话概括规则；适用范围、条件、效果与例外在下方分项维护。');
    }
    await form.getByRole('textbox', { name: '名称' }).fill(item.name);
    await form.getByRole('textbox', { name: item.label }).fill(item.summary);
    await form.getByRole('button', { name: '创建资料' }).click();

    const detail = page.getByTestId('story-entity-detail');
    await expect(detail).toContainText(item.name);
    await expect(detail).toContainText(item.summary);
    await detail.getByRole('button', { name: '编辑资料' }).click();
    await detail.getByRole('textbox', { name: item.label }).fill(item.updated);
    await detail.getByRole('button', { name: '保存资料' }).click();
    await expect(detail).toContainText(item.updated);

    const listing = (await (await request.get(
      `/api/story/entities?project_id=${project}&q=${encodeURIComponent(item.name)}`,
    )).json()) as { entities: { kind: string; name: string; summary: string; metadata: Record<string, unknown> }[] };
    const saved = listing.entities.find((entity) => entity.name === item.name);
    expect(saved).toMatchObject({ kind: item.kind, summary: item.updated });
    expect(saved?.metadata).not.toHaveProperty('summary');
  }
});

test('地点卡显示相关人物认知，并能独立搜索另一端登记有方向的关系', async ({ page, request }) => {
  const placeName = `认知地点-${stamp}`;
  const personName = `认知人物-${stamp}`;
  const counterpartName = `关系另一端-${stamp}`;
  const placeResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'place', name: placeName, summary: '有旧隧道的港口' },
  });
  const personResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: personName, summary: '夜班守望者' },
  });
  const counterpartResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: counterpartName, summary: '港口引水人' },
  });
  expect(placeResponse.status()).toBe(200);
  expect(personResponse.status()).toBe(200);
  expect(counterpartResponse.status()).toBe(200);
  const place = (await placeResponse.json()) as { id: string };
  const person = (await personResponse.json()) as { id: string };
  const counterpart = (await counterpartResponse.json()) as { id: string };
  const cognition = await request.post(`/api/story/cognitions?project_id=${project}`, {
    data: {
      knower_entity_id: person.id,
      record_type: 'entity',
      record_id: place.id,
      stance: 'unaware',
      content: `${personName}不知道旧隧道入口。`,
    },
  });
  expect(cognition.status()).toBe(200);

  await openStoryFace(page);
  await searchStoryEntities(page, placeName);
  await page.getByRole('treeitem', { name: placeName }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  await openAdvancedMaterialDetails(page);
  await expect(page.getByRole('region', { name: '相关人物认知摘要' })).toContainText('明确不知情');
  await expect(page.getByRole('region', { name: '相关人物认知摘要' })).toContainText(`${personName}不知道旧隧道入口。`);

  await detail.getByRole('button', { name: '登记一条关系' }).click();
  await detail.getByRole('textbox', { name: '搜索另一端资料' }).fill(counterpartName);
  await detail.getByRole('button', { name: '搜索另一端' }).click();
  await chooseProjectOption(page, '关系另一端', new RegExp(counterpartName), detail);
  await chooseProjectOption(page, '当前资料在关系中的位置', '当前资料是终点', detail);
  await chooseProjectOption(page, '关系类型', /位于|地点/, detail);
  await detail.getByRole('button', { name: '确认登记关系' }).click();
  await expect(page.getByTestId('story-panel').getByText(/关系已登记/)).toBeVisible();

  const saved = (await (await request.get(
    `/api/story/relationships?project_id=${project}&entity_id=${place.id}`,
  )).json()) as { relationships: { source_entity_id: string; target_entity_id: string; relation_type: string }[] };
  expect(saved.relationships).toContainEqual(expect.objectContaining({
    source_entity_id: counterpart.id,
    target_entity_id: place.id,
    relation_type: 'located_in',
  }));
  await expect(detail).toContainText(counterpartName);
});

test('读不到的那一面说"读不到"，不说"没有"', async ({ page }) => {
  await page.route('**/api/story/entities?**', (route) => route.abort());
  await openStoryFace(page);

  await expect(page.getByText(/读不到这一面/)).toBeVisible();
  await expect(page.getByText('这一面还没有条目。')).toBeHidden();
  await page.unroute('**/api/story/entities?**');
});

test('资料树按别名搜索同一稳定 ID，支持键盘导航与窄屏列表/详情切换', async ({ page, request }) => {
  const name = `北岸引水人-${stamp}`;
  const alias = `守塔人别名-${stamp}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, aliases: [alias], summary: '负责夜航' },
  });
  expect(created.status()).toBe(200);
  const row = (await created.json()) as { id: string };

  await page.setViewportSize({ width: 390, height: 844 });
  await openStoryFace(page);
  await searchStoryEntities(page, alias);

  const tree = page.getByRole('tree', { name: '资料库列表' });
  const category = tree.getByRole('treeitem', { name: /人物/ });
  const entity = tree.locator(`[data-tree-key="entity:${row.id}"]`);
  await expect(entity).toContainText(alias);
  await category.focus();
  await category.press('ArrowDown');
  await expect(entity).toBeFocused();
  await entity.press('Enter');

  await expect(page.getByRole('complementary', { name: `${name}详情` })).toBeVisible();
  await expect(page.getByTestId('story-entity-list-pane')).toBeHidden();
});

test('局部图按当前焦点读取，关系证据可打开本页之外的资料', async ({ page, request }) => {
  const focusName = `图谱焦点-${stamp}`;
  const neighborName = `图谱邻居-${stamp}`;
  const evidence = `图谱原文证据-${stamp}`;
  const focusResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: focusName, summary: '图谱测试焦点' },
  });
  const neighborResponse = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: neighborName, summary: '通过局部图打开' },
  });
  expect(focusResponse.status()).toBe(200);
  expect(neighborResponse.status()).toBe(200);
  const focus = (await focusResponse.json()) as { id: string };
  const neighbor = (await neighborResponse.json()) as { id: string };
  const relationship = await request.post(`/api/story/relationships?project_id=${project}`, {
    data: {
      source_entity_id: focus.id,
      target_entity_id: neighbor.id,
      relation_type: 'friend',
      evidence: [{ source: '第一章.md', locator: '段 7', quote: evidence }],
    },
  });
  expect(relationship.status()).toBe(200);

  await page.setViewportSize({ width: 390, height: 844 });
  await openStoryFace(page);
  await searchStoryEntities(page, focusName);
  await page.getByRole('treeitem', { name: focusName }).click();
  // 局部图收进了卡头的「⋯」（Figma 204：卡头只留 编辑 与 ⋯）。
  // 中栏页头也有一个「更多」，所以要限定在这张资料卡里点。
  const card = page.getByTestId('story-entity-detail');
  await card.getByRole('button', { name: '更多' }).click();
  await card.getByRole('menuitem', { name: '查看局部图' }).click();

  const relationList = page.getByRole('region', { name: '局部图关系清单' });
  await relationList.getByRole('button', { name: new RegExp(`${focusName}.*${neighborName}`) }).click();
  await relationList.getByRole('button', { name: '打开资料与证据' }).click();

  await expect(page.getByRole('complementary', { name: `${neighborName}详情` })).toBeVisible();
  await expect(page.getByTestId('story-entity-list-pane')).toBeHidden();
  await page.getByTestId('story-entity-detail').getByRole('button', { name: '故事关联', exact: true }).click();
  await expect(page.getByRole('region', { name: '关联人物与地点' })).toContainText(evidence);
});

/** §10.1 链路里的「Story Commit」那一步：从界面存版、看差异、回退结构化状态。 */
test('历史面：存一版 → 服务端算差异 → 确认后结构化状态回去、正文一个字都不动', async ({
  page,
  request,
}) => {
  const kept = `守塔人-${stamp}`;
  const added = `访客-${stamp}`;
  const commitMessage = `定稿前-${stamp}`;
  const commitCount = async () =>
    ((await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits ?? [])
      .length;

  await openStoryFace(page);
  // ① 先有一条设定是"那一版里有"的：也从界面登记，不用 API 造现场。
  await openNewEntityCard(page);
  await page.getByRole('textbox', { name: '名称' }).fill(kept);
  await page.getByRole('button', { name: '创建资料' }).click();
  await expect(
    page.getByTestId('story-notice').filter({ hasText: '人物.md' }),
  ).toContainText('人物.md');

  // ② 存为一版：列表里那一行必须是服务端答回来的，不是界面自己添的。
  await page.getByTestId('app-nav-rail').getByRole('button', { name: /^版本管理/ }).click();
  await expect(page.getByTestId('version-canon')).toBeVisible();
  await page.getByLabel('本版说明').fill(commitMessage);
  await page.getByRole('button', { name: '存为新版本' }).click();
  const row = page.getByTestId('version-commit-row').filter({ hasText: commitMessage });
  await expect(row).toBeVisible();
  const listed = (await (await request.get(`/api/story/commits?project_id=${project}`)).json())
    .commits;
  expect(listed.map((item: { message: string }) => item.message)).toContain(commitMessage);
  const commitsAfterCreate = listed.length;

  // ③ 再登记一条：这一条应当被回退掉 —— 但它落进正文的那一段不该跟着回去。
  await openStoryFace(page);
  await selectStoryFace(page, '资料库');
  await openNewEntityCard(page);
  await page.getByRole('textbox', { name: '名称' }).fill(added);
  await page.getByRole('button', { name: '创建资料' }).click();
  const addedDetail = page.getByTestId('story-entity-detail');
  await expect(addedDetail).toContainText(added);
  await backToList(page);
  await searchStoryEntities(page, added);
  await expect(page.locator('[data-testid="story-entity-row"]', { hasText: added })).toBeVisible();
  expect(await serverNote(request, '人物.md')).toContain(added);

  // ④ 差异是服务端算的（`diff_commit`），界面只报它答回来的那几组。
  await page.getByTestId('app-nav-rail').getByRole('button', { name: /^版本管理/ }).click();
  await row.click();
  await expect(page.getByTestId('version-collection-entities')).toContainText('1 新增');

  // ⑤ 确认回退正典：正文留着新写的那一段，结构化索引回到那一版。
  await page.getByRole('button', { name: '确认回退正典' }).click();
  const confirmDialog = page.getByRole('dialog', { name: '确认回退正典' });
  await expect(confirmDialog).toBeVisible();
  await confirmDialog.getByRole('button', { name: '确认回退', exact: true }).click();
  await expect(
    page.getByTestId('version-diff').getByRole('status').filter({ hasText: '已回退正典' }),
  ).toContainText('已回退正典');

  const gone = (await (
    await request.get(
      `/api/story/entities?project_id=${project}&q=${encodeURIComponent(added)}&status=active`,
    )
  ).json()).entities;
  expect(gone.map((item: { name: string }) => item.name)).not.toContain(added);
  const still = (await (
    await request.get(
      `/api/story/entities?project_id=${project}&q=${encodeURIComponent(kept)}&status=active`,
    )
  ).json()).entities;
  expect(still.map((item: { name: string }) => item.name)).toContain(kept);
  // 这一句是那句承诺的反面证据：恢复"没有"把正文一起倒回去。
  expect(await serverNote(request, '人物.md')).toContain(added);
  // 服务端自己存了 checkpoint，再发布一条 Restore —— 历史只会往前长。
  expect(await commitCount()).toBeGreaterThan(commitsAfterCreate);
});

test('读不到故事历史时说"读不到"，不说"还没有提交"', async ({ page }) => {
  await page.route('**/api/story/commits?**', (route) => route.abort());
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: /^版本管理/ }).click();

  await expect(page.getByText(/读不到正典历史/)).toBeVisible();
  await expect(page.getByText(/还没有提交/)).toBeHidden();
  await page.unroute('**/api/story/commits?**');
});
test('事实那一面能从界面登记并改状态：写进去的与读回来的都以服务端为准', async ({ page, request }) => {
  const subject = `守塔人-${stamp}`;
  const predicate = `守着-${stamp}`;

  await openStoryFace(page);
  await openNewEntityCard(page);
  await page.getByRole('textbox', { name: '名称' }).fill(subject);
  await page.getByRole('button', { name: '创建资料' }).click();
  await expect(
    page.getByTestId('story-notice').filter({ hasText: '人物.md' }),
  ).toContainText('人物.md');

  await selectStoryFace(page, '事实');
  // 主体候选是服务端读回来的那一条设定，不是让作者填 id。
  await chooseProjectOption(page, '事实主体', subject);
  await page.getByLabel('事实谓语').fill(predicate);
  await page.getByLabel('事实对象').fill('灯塔');
  await page.getByRole('button', { name: '登记事实' }).click();

  const row = page.locator('[data-testid="story-fact-row"]', { hasText: predicate });
  await expect(row).toBeVisible();
  const listed = (await (await request.get(`/api/story/facts?project_id=${project}`)).json()).facts;
  const staged = listed.find((item: { predicate: string }) => item.predicate === predicate);
  expect(staged, '界面上有这一行，服务端却没有这条事实').toBeTruthy();
  expect(staged.status).toBe('active');
  expect(staged.subject_entity_id).toBeTruthy();

  const factStatus = row.getByRole('button', { name: /事实状态/ });
  await chooseProjectOption(page, '事实状态', '有争议', row);
  await expect(factStatus).toContainText('有争议');
  await expect(row).toContainText('有争议');
  const after = (
    await (await request.get(`/api/story/facts?project_id=${project}`)).json()
  ).facts.find((item: { predicate: string }) => item.predicate === predicate);
  expect(after.status).toBe('disputed');
  // K02 现在由服务端在作者更新后轮换 revision；界面收到的是新的 CAS 令牌。
  expect(after.revision_id).not.toBe(staged.revision_id);
  expect(after.updated_at).not.toBe(staged.updated_at);
  // 改完还能再改一次：前置条件认的是当前那一版，不是一次性消耗品。
  await chooseProjectOption(page, '事实状态', '已归档', row);
  await expect(factStatus).toContainText('已归档');
  await expect(row).toContainText('已归档');
});

test('服务端不收的登记不进列表，原因写在屏幕上', async ({ page, request }) => {
  const subject = `缺对象的人-${stamp}`;
  const predicate = `没有对象-${stamp}`;

  await openStoryFace(page);
  await openNewEntityCard(page);
  await page.getByRole('textbox', { name: '名称' }).fill(subject);
  await page.getByRole('button', { name: '创建资料' }).click();
  await expect(
    page.getByTestId('story-notice').filter({ hasText: '人物.md' }),
  ).toContainText('人物.md');
  await selectStoryFace(page, '事实');
  await chooseProjectOption(page, '事实主体', subject);
  await page.getByLabel('事实谓语').fill(predicate);
  // 对象留空：`create_fact` 会答"必须有对象"，界面不许把这条自己补成一行。
  await page.getByRole('button', { name: '登记事实' }).click();

  await expect(page.getByTestId('story-notice')).toContainText(
    'fact requires object_entity_id or object_value',
  );
  await expect(page.locator('[data-testid="story-fact-row"]', { hasText: predicate })).toHaveCount(0);
  const listed = (await (await request.get(`/api/story/facts?project_id=${project}`)).json()).facts;
  expect(listed.some((item: { predicate: string }) => item.predicate === predicate)).toBe(false);
});

test('伏笔能从界面登记，读回的是服务端答回来的那一行', async ({ page, request }) => {
  const title = `门外的人-${stamp}`;

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  await page.getByLabel('伏笔标题').fill(title);
  await page.getByLabel('伏笔简介').fill('第一条伏笔');
  await page.getByRole('button', { name: '登记伏笔' }).click();

  await expect(page.locator('[data-testid="story-thread-row"]', { hasText: title })).toBeVisible();
  const listed = (await (await request.get(`/api/story/threads?project_id=${project}`)).json()).threads;
  const staged = listed.find((item: { title: string }) => item.title === title);
  expect(staged, '界面上有这条伏笔，服务端没有').toBeTruthy();
  // 状态是服务端定的默认值，界面没有替作者选一个。
  expect(staged.status).toBe('open');
});

test('作者登记的事件带 Story Commit，可供多条故事线复用且不会暗中生成节点', async ({ page, request }) => {
  const firstTitle = `盐帮的债-${stamp}`;
  const secondTitle = `潮线帮的船-${stamp}`;
  const eventTitle = `门外人现身-${stamp}`;
  const commitMessage = `登记事件-${stamp}`;
  const first = await request.post(`/api/story/threads?project_id=${project}`, {
    data: { title: firstTitle, summary: '第一条线' },
  });
  const second = await request.post(`/api/story/threads?project_id=${project}`, {
    data: { title: secondTitle, summary: '第二条线' },
  });
  expect(first.status()).toBe(200);
  expect(second.status()).toBe(200);
  const firstId = (await first.json()).id as string;
  const secondId = (await second.json()).id as string;
  const position = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `第八章门廊-${stamp}`, ordinal: 800 },
  });
  expect(position.status()).toBe(200);
  const positionId = (await position.json()).id as string;

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  const firstLine = page.locator('[data-testid="story-thread-row"]', { hasText: firstTitle });
  await firstLine.getByRole('button', { name: '查看章节进展' }).click();
  await expect(firstLine.getByText('这条故事线还没有进展记录。')).toBeVisible();
  await page.getByRole('button', { name: '项目事件' }).click();
  const projectEvents = page.getByRole('region', { name: '项目事件' });
  await projectEvents.getByRole('button', { name: '新增项目事件' }).click();
  await projectEvents.getByLabel('事件标题').fill(eventTitle);
  await projectEvents.getByLabel('事件简介').fill('她把账簿放在门槛上');
  await chooseProjectOption(page, '事件发生状态', '计划中', projectEvents);
  await chooseProjectOption(page, '故事时点（故事内顺序，可选）', new RegExp(`第八章门廊-${stamp}`), projectEvents);
  await projectEvents.getByText('自定义变更说明（可选，留空自动生成）').click();
  await projectEvents.getByRole('textbox', { name: '本次事件提交说明（Story Commit）' }).fill(commitMessage);
  await projectEvents.getByRole('button', { name: '登记事件' }).click();
  await expect(projectEvents.getByRole('status')).toContainText('Story Commit');

  const events = (await (await request.get(`/api/story/events?project_id=${project}`)).json()).events;
  const created = events.find((event: { title: string }) => event.title === eventTitle);
  expect(created, '事件没有从服务端读回来').toMatchObject({
    occurrence: 'planned', position_id: positionId,
  });
  const nodeList = await request.get(`/api/story/threads/${firstId}/nodes?project_id=${project}`);
  expect((await nodeList.json()).nodes).toEqual([]);
  const history = (await (
    await request.get(`/api/story/commits?project_id=${project}`)
  ).json()).commits;
  const commit = history.find((item: { message: string }) => item.message === commitMessage);
  expect(commit).toBeTruthy();
  const snapshot = await request.get(`/api/story/commits/${commit.id}?project_id=${project}`);
  expect((await snapshot.json()).snapshot.events.map((event: { id: string }) => event.id)).toContain(created.id);

  await projectEvents.getByRole('button', { name: '返回故事线' }).click();
  const secondLine = page.locator('[data-testid="story-thread-row"]', { hasText: secondTitle });
  await secondLine.getByRole('button', { name: '查看章节进展' }).click();
  await chooseProjectOption(page, '关联事件', new RegExp(eventTitle), secondLine);
  await expect(secondLine.getByRole('button', { name: /关联事件/ })).toContainText(eventTitle);
  expect(await request.get(`/api/story/threads/${secondId}/nodes?project_id=${project}`).then(async (r) => (await r.json()).nodes)).toEqual([]);
});

test('作者可编辑与移除共享事件；节点同步，Story Commit 可恢复关联', async ({ page, request }) => {
  const threadTitle = `旧港暗号-${stamp}`;
  const eventTitle = `巡夜人敲门-${stamp}`;
  const updatedTitle = `巡夜人递来信封-${stamp}`;
  const editMessage = `事件改为已发生-${stamp}`;
  const deleteMessage = `移除重复事件-${stamp}`;
  const threadResponse = await request.post(`/api/story/threads?project_id=${project}`, {
    data: { title: threadTitle, summary: '接收一封信' },
  });
  expect(threadResponse.status()).toBe(200);
  const threadId = (await threadResponse.json()).id as string;
  const positionResponse = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `旧港夜里-${stamp}`, ordinal: 850 },
  });
  expect(positionResponse.status()).toBe(200);
  const positionId = (await positionResponse.json()).id as string;
  const eventResponse = await request.post(`/api/story/events?project_id=${project}`, {
    data: {
      title: eventTitle,
      summary: '敲门后留下空信封',
      position_id: positionId,
      occurrence: 'planned',
    },
  });
  expect(eventResponse.status()).toBe(200);
  const event = await eventResponse.json();
  const nodeResponse = await request.post(`/api/story/threads/${threadId}/nodes?project_id=${project}`, {
    data: { stage: 'plant', event_id: event.id, note: '线索尚未兑现' },
  });
  expect(nodeResponse.status()).toBe(200);
  const initialNode = await nodeResponse.json();

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  const line = page.locator('[data-testid="story-thread-row"]', { hasText: threadTitle });
  await line.getByRole('button', { name: '查看章节进展' }).click();
  const lineEvents = line.getByRole('region', { name: '本线事件卡片' });
  await lineEvents.getByRole('button', { name: `在项目事件中查看 ${eventTitle}` }).click();
  const projectEvents = page.getByRole('region', { name: '项目事件' });
  await projectEvents.getByRole('button', { name: `编辑事件 ${eventTitle}` }).click();
  await projectEvents.getByLabel('事件标题').fill(updatedTitle);
  await projectEvents.getByLabel('事件简介').fill('她递来盖着盐渍的信封');
  await chooseProjectOption(page, '事件发生状态', '已发生', projectEvents);
  await projectEvents.getByText('自定义变更说明（可选，留空自动生成）').click();
  await projectEvents.getByRole('textbox', { name: '本次事件修改说明（Story Commit）' }).fill(editMessage);
  await projectEvents.getByRole('button', { name: '保存事件' }).click();
  await expect(projectEvents.getByRole('status')).toContainText('事件已更新；Story Commit');

  const updated = (await (await request.get(`/api/story/events?project_id=${project}`)).json())
    .events.find((item: { id: string }) => item.id === event.id);
  expect(updated).toMatchObject({ title: updatedTitle, occurrence: 'occurred', position_id: positionId });
  expect(updated.revision_id).not.toBe(event.revision_id);
  const afterEditNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(afterEditNodes[0]).toMatchObject({ event_id: event.id, occurrence: 'occurred' });
  expect(afterEditNodes[0].revision_id).not.toBe(initialNode.revision_id);
  const commitsAfterEdit = (await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits;
  const editCommit = commitsAfterEdit.find((item: { message: string }) => item.message === editMessage);
  expect(editCommit, '事件编辑没有创建可恢复的 Story Commit').toBeTruthy();

  await projectEvents.getByRole('button', { name: `移除事件 ${updatedTitle}` }).click();
  await projectEvents.getByRole('textbox', { name: '事件移除提交说明（Story Commit）' }).fill(deleteMessage);
  await projectEvents.getByRole('button', { name: `确认移除事件 ${updatedTitle}` }).click();
  await expect(projectEvents.getByRole('status')).toContainText('事件已移除；Story Commit');
  const afterDeleteEvents = (await (await request.get(`/api/story/events?project_id=${project}`)).json()).events;
  expect(afterDeleteEvents.some((item: { id: string }) => item.id === event.id)).toBe(false);
  const afterDeleteNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(afterDeleteNodes[0]).toMatchObject({ event_id: null, occurrence: 'occurred' });

  const restored = await request.post(
    `/api/story/commits/${editCommit.id}/restore?project_id=${project}`,
    { data: { message: `恢复事件关联-${stamp}` } },
  );
  expect(restored.status()).toBe(200);
  const restoredEvents = (await (await request.get(`/api/story/events?project_id=${project}`)).json()).events;
  expect(restoredEvents.find((item: { id: string }) => item.id === event.id)).toMatchObject({
    title: updatedTitle, occurrence: 'occurred',
  });
  const restoredNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(restoredNodes[0]).toMatchObject({ event_id: event.id, occurrence: 'occurred' });
});

test('作者可提交、编辑和恢复故事线节点，计划事件状态始终一致', async ({ page, request }) => {
  const threadTitle = `盐船的去向-${stamp}`;
  const eventTitle = `账簿尚未找到-${stamp}`;
  const initialNote = `渡口留有空柜-${stamp}`;
  const updatedNote = `账簿曾在东岸出现-${stamp}`;
  const createMessage = `埋下账簿线索-${stamp}`;
  const editMessage = `推进账簿线索-${stamp}`;
  const deleteMessage = `移除重复节点-${stamp}`;
  const threadResponse = await request.post(`/api/story/threads?project_id=${project}`, {
    data: { title: threadTitle, summary: '寻找账簿' },
  });
  expect(threadResponse.status()).toBe(200);
  const threadId = (await threadResponse.json()).id as string;
  const eventResponse = await request.post(`/api/story/events?project_id=${project}`, {
    data: { title: eventTitle, occurrence: 'planned' },
  });
  expect(eventResponse.status()).toBe(200);
  const event = await eventResponse.json();

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  const line = page.locator('[data-testid="story-thread-row"]', { hasText: threadTitle });
  await line.getByRole('button', { name: '查看章节进展' }).click();
  await chooseProjectOption(page, '关联事件', new RegExp(eventTitle), line);
  await line.getByLabel('进展说明').fill(initialNote);
  await line.getByRole('textbox', { name: '本次进展提交说明（Story Commit）' }).fill(createMessage);
  await line.getByRole('button', { name: '登记进展' }).click();
  await expect(line.getByRole('status')).toContainText('Story Commit');

  const createdNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(createdNodes).toHaveLength(1);
  const node = createdNodes[0];
  expect(node).toMatchObject({ stage: 'plant', event_id: event.id, occurrence: 'planned', note: initialNote });
  const createCommits = (await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits;
  expect(createCommits.some((item: { message: string }) => item.message === createMessage)).toBe(true);

  await line.getByRole('button', { name: `编辑进展项 ${node.id}` }).click();
  await chooseProjectOption(page, '进展阶段', '推进', line);
  await line.getByLabel('进展说明').fill(updatedNote);
  await line.getByRole('textbox', { name: '本次进展修改说明（Story Commit）' }).fill(editMessage);
  await line.getByRole('button', { name: '保存进展' }).click();
  await expect(line.getByRole('status')).toContainText('Story Commit');
  const updatedNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(updatedNodes[0]).toMatchObject({ stage: 'progress', event_id: event.id, occurrence: 'planned', note: updatedNote });
  expect(updatedNodes[0].revision_id).not.toBe(node.revision_id);
  const commitsAfterEdit = (await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits;
  const editCommit = commitsAfterEdit.find((item: { message: string }) => item.message === editMessage);
  expect(editCommit).toBeTruthy();

  await line.getByRole('button', { name: `移除进展项 ${node.id}` }).click();
  await line.getByRole('textbox', { name: '移除进展提交说明（Story Commit）' }).fill(deleteMessage);
  await line.getByRole('button', { name: '确认移除进展' }).click();
  await expect(line.getByRole('status')).toContainText('Story Commit');
  expect((await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes).toEqual([]);

  const restored = await request.post(
    `/api/story/commits/${editCommit.id}/restore?project_id=${project}`,
    { data: { message: `恢复账簿线索-${stamp}` } },
  );
  expect(restored.status()).toBe(200);
  const restoredNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(restoredNodes).toHaveLength(1);
  expect(restoredNodes[0]).toMatchObject({ stage: 'progress', event_id: event.id, occurrence: 'planned', note: updatedNote });
});

test('故事线按章节分开展示已发生与计划中的进展，并能定位当前章节版本的事件证据', async ({ page, request }) => {
  const chapterTitle = `第八章-${stamp}`;
  const laterChapterTitle = `第九章-${stamp}`;
  const chapterContent = '信封上没有署名。守塔人把它放回桌上。';
  const threadTitle = `旧港线索-${stamp}`;
  const eventTitle = `无名信封-${stamp}`;
  const createdChapter = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      note_path: `故事线验收/${stamp}-八.md`, title: chapterTitle, content: chapterContent, status: 'drafting',
    },
  });
  const laterChapter = await request.post(`/api/story/chapters?project_id=${project}`, {
    data: {
      note_path: `故事线验收/${stamp}-九.md`, title: laterChapterTitle, content: '# 第九章\n后续发生。', status: 'drafting',
    },
  });
  expect(createdChapter.status()).toBe(200);
  expect(laterChapter.status()).toBe(200);
  const chapter = await createdChapter.json() as {
    id: string; note_path: string; current_revision_id: string;
  };
  const later = await laterChapter.json() as { id: string };
  const firstPosition = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `故事时点一-${stamp}`, chapter_id: chapter.id, ordinal: 1 },
  });
  const laterPosition = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `故事时点二-${stamp}`, chapter_id: later.id, ordinal: 2 },
  });
  expect(firstPosition.status()).toBe(200);
  expect(laterPosition.status()).toBe(200);
  const firstPositionId = (await firstPosition.json()).id as string;
  const laterPositionId = (await laterPosition.json()).id as string;
  const thread = await request.post(`/api/story/threads?project_id=${project}`, {
    data: { title: threadTitle, summary: '从旧信封追查港口的来客' },
  });
  expect(thread.status()).toBe(200);
  const threadId = (await thread.json()).id as string;
  for (let index = 0; index < 51; index += 1) {
    const filler = await request.post(`/api/story/events?project_id=${project}`, {
      data: {
        title: `早期分页事件-${stamp}-${index}`,
        occurrence: 'planned', confirm: true, message: `登记分页事件-${stamp}-${index}`,
      },
    });
    expect(filler.status()).toBe(200);
  }
  const event = await request.post(`/api/story/events?project_id=${project}`, {
    data: {
      title: eventTitle,
      summary: '封口没有留下寄件人姓名。',
      position_id: firstPositionId,
      occurrence: 'occurred',
      evidence: [{
        source: chapter.note_path,
        locator: '段落 1',
        quote: '信封上没有署名',
        revision_id: chapter.current_revision_id,
        start: 0,
        end: 7,
      }],
      confirm: true,
      message: `登记无名信封-${stamp}`,
    },
  });
  expect(event.status()).toBe(200);
  const eventId = (await event.json()).id as string;
  const eventFirstPage = (await (await request.get(
    `/api/story/events?project_id=${project}&limit=50&offset=0`,
  )).json()).events as { id: string }[];
  expect(eventFirstPage.map((row) => row.id)).not.toContain(eventId);
  const occurredNode = await request.post(`/api/story/threads/${threadId}/nodes?project_id=${project}`, {
    data: { stage: 'plant', event_id: eventId, note: `第八章埋下的线索-${stamp}` },
  });
  const plannedNode = await request.post(`/api/story/threads/${threadId}/nodes?project_id=${project}`, {
    data: {
      stage: 'payoff', position_id: laterPositionId, occurrence: 'planned', note: `第九章计划回收-${stamp}`,
    },
  });
  expect(occurredNode.status()).toBe(200);
  expect(plannedNode.status()).toBe(200);

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  const line = page.locator('[data-testid="story-thread-row"]', { hasText: threadTitle });
  await line.getByRole('button', { name: '查看章节进展' }).click();
  const occurred = line.getByRole('region', { name: '已发生进展' });
  const planned = line.getByRole('region', { name: '计划中进展' });
  await expect(occurred).toContainText(`第八章埋下的线索-${stamp}`);
  await expect(occurred).toContainText(`章节：${chapterTitle}`);
  await expect(planned).toContainText(`第九章计划回收-${stamp}`);
  await expect(planned).toContainText(`章节：${laterChapterTitle}`);

  await chooseProjectOption(page, '按章节筛选进展', chapterTitle, line);
  await expect(occurred).toContainText(`第八章埋下的线索-${stamp}`);
  await expect(planned).toContainText('本章暂无计划中进展。');
  await expect(planned).not.toContainText(`第九章计划回收-${stamp}`);

  const linkedEvents = line.getByRole('region', { name: '本线事件卡片' });
  await expect(linkedEvents).toContainText(`章节：${chapterTitle}`);
  await expect(linkedEvents).toContainText(`故事时点（故事内顺序）：故事时点一-${stamp}`);
  const eventLink = linkedEvents.getByRole('button', { name: `在项目事件中查看 ${eventTitle}` });
  await eventLink.click();
  const projectEvents = page.getByRole('region', { name: '项目事件' });
  const focusedEvent = projectEvents.getByRole('button', { name: `查看事件 ${eventTitle}` });
  await expect(focusedEvent).toBeFocused();
  const focusedEventVisibleWithinPanel = await focusedEvent.evaluate((element) => {
    const panel = element.closest('[aria-label="项目事件"]');
    if (!panel) return false;
    const eventRect = element.getBoundingClientRect();
    const panelRect = panel.getBoundingClientRect();
    const visibleTop = panelRect.top + panel.clientTop;
    const visibleBottom = visibleTop + panel.clientHeight;
    return eventRect.top >= visibleTop && eventRect.bottom <= visibleBottom;
  });
  expect(focusedEventVisibleWithinPanel).toBe(true);
  await projectEvents.getByText('原文证据（1）').click();
  const initialScripts = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  let releaseDocumentChunk!: () => void;
  const documentChunkGate = new Promise<void>((resolve) => { releaseDocumentChunk = resolve; });
  const documentChunkRequest = page.waitForRequest((request) =>
    /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(request.url()) && !initialScripts.has(request.url()),
  { timeout: 10_000 });
  await page.route('**/static/assets/*.js', async (route) => {
    if (initialScripts.has(route.request().url())) {
      await route.continue();
      return;
    }
    await documentChunkGate;
    await route.continue();
  });
  await projectEvents.getByRole('button', { name: '核对并打开原文' }).click();
  await documentChunkRequest;
  try {
    await expect(page.getByTestId('文稿-loading')).toBeVisible();
    await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveCount(0);
  } finally {
    releaseDocumentChunk();
  }
  await expect(page.getByRole('button', { name: `关闭 ${chapter.note_path}` })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
  await projectEvents.getByRole('button', { name: '返回故事线' }).click();
  await expect(eventLink).toBeFocused();
});

test('项目事件分页每页最多挂载五十张结果卡，并能访问后续页和返回', async ({ page, request }) => {
  for (let index = 0; index < 51; index += 1) {
    const created = await request.post(`/api/story/events?project_id=${project}`, {
      data: {
        title: `DOM预算事件-${stamp}-${index}`,
        occurrence: 'planned', confirm: true, message: `登记DOM预算事件-${stamp}-${index}`,
      },
    });
    expect(created.status()).toBe(200);
  }

  const firstPage = (await (await request.get(
    `/api/story/events?project_id=${project}&limit=50&offset=0`,
  )).json()).events as { id: string; title: string }[];
  const nextPage = (await (await request.get(
    `/api/story/events?project_id=${project}&limit=50&offset=50`,
  )).json()).events as { id: string; title: string }[];
  expect(firstPage).toHaveLength(50);
  expect(nextPage.length).toBeGreaterThan(0);

  await openStoryFace(page);
  await selectStoryFace(page, '故事线');
  await page.getByRole('button', { name: '项目事件' }).click();
  const projectEvents = page.getByRole('region', { name: '项目事件' });
  const cards = projectEvents.locator('[data-story-result-card]');
  await expect(cards).toHaveCount(50);
  await expect(projectEvents.getByRole('button', { name: `查看事件 ${firstPage[0].title}` })).toBeVisible();

  await projectEvents.getByRole('button', { name: '加载更多事件' }).click();
  await expect.poll(() => cards.count()).toBeLessThanOrEqual(50);
  await expect(cards).not.toHaveCount(0);
  await expect(projectEvents.getByRole('button', { name: `查看事件 ${nextPage[0].title}` })).toBeVisible();
  await expect(projectEvents.getByRole('button', { name: `查看事件 ${firstPage[0].title}` })).toHaveCount(0);

  await projectEvents.getByRole('button', { name: '上一页事件' }).click();
  await expect(cards).toHaveCount(50);
  await expect(projectEvents.getByRole('button', { name: `查看事件 ${firstPage[0].title}` })).toBeVisible();
});
