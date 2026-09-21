import { expect, test, type Page } from '@playwright/test';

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
  await page.getByRole('button', { name: '故事设定' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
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
  await page.getByRole('tab', { name: '历史', exact: true }).click();
  await page.getByLabel('本版说明').fill(commitMessage);
  await page.getByRole('button', { name: '存为新版本' }).click();
  const row = page.locator('[data-testid="history-commit-row"]', { hasText: commitMessage });
  await expect(row).toBeVisible();
  const listed = (await (await request.get(`/api/story/commits?project_id=${project}`)).json())
    .commits;
  expect(listed.map((item: { message: string }) => item.message)).toContain(commitMessage);
  const commitsAfterCreate = listed.length;

  // ③ 再登记一条：这一条应当被回退掉 —— 但它落进正文的那一段不该跟着回去。
  await page.getByRole('tab', { name: '设定', exact: true }).click();
  await page.getByLabel('新设定名称').fill(added);
  await page.getByRole('button', { name: '加入设定' }).click();
  await expect(page.locator('[data-testid="story-entity-row"]', { hasText: added })).toBeVisible();
  expect(await serverNote(request, '人物.md')).toContain(added);

  // ④ 差异是服务端算的（`diff_commit`），界面只报它答回来的那几组。
  await page.getByRole('tab', { name: '历史', exact: true }).click();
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
  await page.getByRole('tab', { name: '历史', exact: true }).click();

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

  await page.getByRole('tab', { name: '事实', exact: true }).click();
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
  // 实测（2026-09-21）：`update_fact` **不自己推进** `revision_id`，它只按调用方声明的
  // `expected_revision_id` 做乐观锁（`_replace_fact` 的 `AND (? IS NULL OR revision_id = ?)`，
  // 冲突形状由 `tests/test_story_api.py:221-237` 守）。所以这里断言的是"确实写了那一行"，
  // 而不是我原先猜的"版本号会 +1"。
  expect(after.revision_id).toBe(staged.revision_id);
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
  await page.getByRole('tab', { name: '事实', exact: true }).click();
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
  await page.getByRole('tab', { name: '伏笔', exact: true }).click();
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
