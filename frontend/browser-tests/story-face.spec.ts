import { expect, test, type Page } from '@playwright/test';
import { openStoryPanel, selectStoryFace } from './story-navigation';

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
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 10);
});

async function openStoryFace(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
}

async function serverNote(request: import('@playwright/test').APIRequestContext, path: string) {
  const read = await request.get(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`);
  expect(read.status()).toBe(200);
  return ((await read.json()) as { content: string }).content;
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

  await line.getByRole('button', { name: '打开 人物.md' }).click();
  // 打开的是那份文档本身（标签上就是它的路径），不是又一个预览。
  await expect(page.getByRole('button', { name: '关闭 人物.md' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
});

test('从界面新登记一条设定：结构化索引与承载文档都要长出来', async ({ page, request }) => {
  const name = `沈二-${stamp}`;
  await openStoryFace(page);

  await page.getByLabel('新设定名称').fill(name);
  await page.getByLabel('新设定简介').fill('船夫');
  await page.getByRole('button', { name: '加入设定' }).click();

  await expect(page.getByTestId('story-panel').getByRole('status')).toContainText('人物.md');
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
  await page.getByRole('textbox', { name: '搜索设定' }).fill(alias);
  await page.getByRole('button', { name: '搜索设定' }).click();

  const tree = page.getByRole('tree', { name: '人物与地点资料树' });
  const category = tree.getByRole('treeitem', { name: /Character/ });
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
  await page.getByRole('textbox', { name: '搜索设定' }).fill(focusName);
  await page.getByRole('button', { name: '搜索设定' }).click();
  await page.getByRole('treeitem', { name: focusName }).click();
  await page.getByRole('button', { name: '查看局部图' }).click();

  const relationList = page.getByRole('region', { name: '局部图关系清单' });
  await relationList.getByRole('button', { name: new RegExp(`${focusName}.*${neighborName}`) }).click();
  await relationList.getByRole('button', { name: '打开资料与证据' }).click();

  await expect(page.getByRole('complementary', { name: `${neighborName}详情` })).toBeVisible();
  await expect(page.getByTestId('story-entity-list-pane')).toBeHidden();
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
  await page.getByLabel('新设定名称').fill(kept);
  await page.getByRole('button', { name: '加入设定' }).click();
  await expect(page.getByTestId('story-panel').getByRole('status')).toContainText('人物.md');

  // ② 存为一版：列表里那一行必须是服务端答回来的，不是界面自己添的。
  await selectStoryFace(page, '历史');
  await page.getByLabel('本版说明').fill(commitMessage);
  await page.getByRole('button', { name: '存为新版本' }).click();
  const row = page.locator('[data-testid="history-commit-row"]', { hasText: commitMessage });
  await expect(row).toBeVisible();
  const listed = (await (await request.get(`/api/story/commits?project_id=${project}`)).json())
    .commits;
  expect(listed.map((item: { message: string }) => item.message)).toContain(commitMessage);
  const commitsAfterCreate = listed.length;

  // ③ 再登记一条：这一条应当被回退掉 —— 但它落进正文的那一段不该跟着回去。
  await selectStoryFace(page, '人物与地点');
  await page.getByLabel('新设定名称').fill(added);
  await page.getByRole('button', { name: '加入设定' }).click();
  await expect(page.locator('[data-testid="story-entity-row"]', { hasText: added })).toBeVisible();
  expect(await serverNote(request, '人物.md')).toContain(added);

  // ④ 差异是服务端算的（`diff_commit`），界面只报它答回来的那几组。
  await selectStoryFace(page, '历史');
  await row.getByRole('button', { name: '看差异' }).click();
  await expect(page.getByTestId('history-collection-entities')).toContainText('1 新增');

  // ⑤ 取消一次不许产生任何写：作者点的是「先不恢复」，历史就还是那一条。
  await row.getByRole('button', { name: '回到这一版' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('不会');
  await expect(dialog).toContainText('Markdown');
  await page.getByRole('button', { name: '先不恢复' }).click();
  await expect(dialog).toBeHidden();
  expect(await commitCount()).toBe(commitsAfterCreate);

  // ⑥ 真的确认之后：正文留着新写的那一段，结构化索引回到那一版。
  await row.getByRole('button', { name: '回到这一版' }).click();
  await page.getByRole('button', { name: '确认回到这一版' }).click();
  await expect(page.getByTestId('story-panel').getByRole('status')).toContainText('正文文件没有被改动');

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

test('读不到故事历史时说"读不到"，不说"还没有一条提交"', async ({ page }) => {
  await page.route('**/api/story/commits?**', (route) => route.abort());
  await openStoryFace(page);
  await selectStoryFace(page, '历史');

  await expect(page.getByText(/读不到故事历史/)).toBeVisible();
  await expect(page.getByText(/还没有一条提交/)).toBeHidden();
  await page.unroute('**/api/story/commits?**');
});
test('事实那一面能从界面登记并改状态：写进去的与读回来的都以服务端为准', async ({ page, request }) => {
  const subject = `守塔人-${stamp}`;
  const predicate = `守着-${stamp}`;

  await openStoryFace(page);
  await page.getByLabel('新设定名称').fill(subject);
  await page.getByRole('button', { name: '加入设定' }).click();
  await expect(page.getByTestId('story-panel').getByRole('status')).toContainText('人物.md');

  await selectStoryFace(page, '事实');
  // 主体候选是服务端读回来的那一条设定，不是让作者填 id。
  await page.getByLabel('事实主体').selectOption({ label: subject });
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

  await row.locator('select').selectOption('disputed');
  await expect(row).toContainText('disputed');
  const after = (
    await (await request.get(`/api/story/facts?project_id=${project}`)).json()
  ).facts.find((item: { predicate: string }) => item.predicate === predicate);
  expect(after.status).toBe('disputed');
  // K02 现在由服务端在作者更新后轮换 revision；界面收到的是新的 CAS 令牌。
  expect(after.revision_id).not.toBe(staged.revision_id);
  expect(after.updated_at).not.toBe(staged.updated_at);
  // 改完还能再改一次：前置条件认的是当前那一版，不是一次性消耗品。
  await row.locator('select').selectOption('archived');
  await expect(row).toContainText('archived');
});

test('服务端不收的登记不进列表，原因写在屏幕上', async ({ page, request }) => {
  const subject = `缺对象的人-${stamp}`;
  const predicate = `没有对象-${stamp}`;

  await openStoryFace(page);
  await page.getByLabel('新设定名称').fill(subject);
  await page.getByRole('button', { name: '加入设定' }).click();
  await selectStoryFace(page, '事实');
  await page.getByLabel('事实主体').selectOption({ label: subject });
  await page.getByLabel('事实谓语').fill(predicate);
  // 对象留空：`create_fact` 会答"必须有对象"，界面不许把这条自己补成一行。
  await page.getByRole('button', { name: '登记事实' }).click();

  await expect(page.getByTestId('story-panel').getByRole('status')).toContainText(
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
  await firstLine.getByRole('button', { name: '查看节点' }).click();
  await expect(firstLine.getByText('这条故事线还没有节点。')).toBeVisible();
  await firstLine.getByRole('button', { name: '新增独立事件' }).click();
  await firstLine.getByLabel('事件标题').fill(eventTitle);
  await firstLine.getByLabel('事件简介').fill('她把账簿放在门槛上');
  await firstLine.getByLabel('事件发生状态').selectOption('planned');
  await firstLine.getByLabel('事件故事位置').selectOption(positionId);
  await firstLine.getByLabel('事件提交说明').fill(commitMessage);
  await firstLine.getByRole('button', { name: '登记事件' }).click();
  await expect(firstLine.getByRole('status')).toContainText('Story Commit');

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

  const secondLine = page.locator('[data-testid="story-thread-row"]', { hasText: secondTitle });
  await secondLine.getByRole('button', { name: '查看节点' }).click();
  await secondLine.getByLabel('关联事件').selectOption(created.id);
  await expect(secondLine.getByLabel('关联事件')).toHaveValue(created.id);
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
  await line.getByRole('button', { name: '查看节点' }).click();
  await expect(line.getByRole('button', { name: `编辑事件 ${eventTitle}` })).toBeVisible();

  await line.getByRole('button', { name: `编辑事件 ${eventTitle}` }).click();
  await line.getByLabel('事件标题').fill(updatedTitle);
  await line.getByLabel('事件简介').fill('她递来盖着盐渍的信封');
  await line.getByLabel('事件发生状态').selectOption('occurred');
  await line.getByLabel('事件提交说明').fill(editMessage);
  await line.getByRole('button', { name: '保存事件' }).click();
  await expect(line.getByRole('status')).toContainText('事件已更新；Story Commit');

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

  await line.getByRole('button', { name: `移除事件 ${updatedTitle}` }).click();
  await line.getByLabel('事件移除提交说明').fill(deleteMessage);
  await line.getByRole('button', { name: `确认移除事件 ${updatedTitle}` }).click();
  await expect(line.getByRole('status')).toContainText('事件已移除；Story Commit');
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
  await line.getByRole('button', { name: '查看节点' }).click();
  await expect(line.getByLabel('关联事件').locator('option', { hasText: eventTitle })).toHaveCount(1);
  await line.getByLabel('关联事件').selectOption(event.id);
  await line.getByLabel('节点说明').fill(initialNote);
  await line.getByLabel('节点提交说明').fill(createMessage);
  await line.getByRole('button', { name: '登记节点' }).click();
  await expect(line.getByRole('status')).toContainText('Story Commit');

  const createdNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(createdNodes).toHaveLength(1);
  const node = createdNodes[0];
  expect(node).toMatchObject({ stage: 'plant', event_id: event.id, occurrence: 'planned', note: initialNote });
  const createCommits = (await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits;
  expect(createCommits.some((item: { message: string }) => item.message === createMessage)).toBe(true);

  await line.getByRole('button', { name: `编辑节点 ${node.id}` }).click();
  await line.getByLabel('节点阶段').selectOption('progress');
  await line.getByLabel('节点说明').fill(updatedNote);
  await line.getByLabel('节点提交说明').fill(editMessage);
  await line.getByRole('button', { name: '保存节点' }).click();
  await expect(line.getByRole('status')).toContainText('Story Commit');
  const updatedNodes = (await (await request.get(
    `/api/story/threads/${threadId}/nodes?project_id=${project}`,
  )).json()).nodes;
  expect(updatedNodes[0]).toMatchObject({ stage: 'progress', event_id: event.id, occurrence: 'planned', note: updatedNote });
  expect(updatedNodes[0].revision_id).not.toBe(node.revision_id);
  const commitsAfterEdit = (await (await request.get(`/api/story/commits?project_id=${project}`)).json()).commits;
  const editCommit = commitsAfterEdit.find((item: { message: string }) => item.message === editMessage);
  expect(editCommit).toBeTruthy();

  await line.getByRole('button', { name: `移除节点 ${node.id}` }).click();
  await line.getByLabel('节点移除提交说明').fill(deleteMessage);
  await line.getByRole('button', { name: '确认移除节点' }).click();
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
