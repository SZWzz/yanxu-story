import { expect, test } from '@playwright/test';
import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';
import { fillSidebarSearch } from './sidebar';

let backend: IsolatedBackend;
let project = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(4691);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
});

test.afterAll(async () => {
  await backend?.stop();
});

async function createCharacter(name: string) {
  const response = await backend.api.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: `${name} 的作者资料` },
  });
  expect(response.status()).toBe(200);
  return (await response.json()) as { id: string; name: string };
}

async function createSession(title: string) {
  const response = await backend.api.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title },
  });
  expect(response.status()).toBe(200);
  return (await response.json()) as { id: string };
}

async function openSession(page: import('@playwright/test').Page, title: string) {
  await fillSidebarSearch(page, title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
}

async function sendAndReadContext(page: import('@playwright/test').Page) {
  const request = page.waitForRequest((item) => item.url().includes('/messages') && item.method() === 'POST');
  const response = page.waitForResponse((item) => item.url().includes('/messages') && item.request().method() === 'POST');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const [sent, accepted] = await Promise.all([request, response]);
  expect(accepted.status()).toBe(202);
  return JSON.parse(sent.postData() ?? '{}') as { context: Record<string, unknown> };
}

test('作者范围为默认值，人物视角与 @ 引用独立并按稳定 ID 发送', async ({ page }) => {
  test.setTimeout(60_000);
  page.setDefaultTimeout(10_000);
  const authorTitle = `作者范围 ${Date.now()}`;
  const povTitle = `人物视角 ${Date.now()}`;
  const author = await createCharacter(`引用人物-${Date.now()}`);
  const pov = await createCharacter(`视角人物-${Date.now()}`);
  await createSession(authorTitle);
  await createSession(povTitle);

  await page.goto(backend.origin);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openSession(page, authorTitle);
  await page.getByLabel('创作要求').fill(`讨论两人的关系 @${author.name}`);
  await page.getByRole('option', { name: new RegExp(`^${author.name}`) }).click();
  await expect(page.getByTestId('pov-status')).toContainText('作者');
  const authorTurn = await sendAndReadContext(page);
  expect(authorTurn.context).toMatchObject({ context_version: 2, work_scope: 'project', knowledge_mode: 'author' });
  expect(authorTurn.context.viewer_entity_id).toBeFalsy();
  expect(authorTurn.context.source_ids).toEqual([]);
  expect(authorTurn.context.mentioned_references).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ source_id: `entity:${author.id}`, kind: 'character', label: author.name }),
    ]),
  );

  await openSession(page, povTitle);
  await page.getByLabel('创作要求').fill(`/视角${pov.name}`);
  await page.getByRole('option', { name: new RegExp(`知识范围 · 人物 · ${pov.name}`) }).click();
  await expect(page.getByTestId('pov-status')).toContainText(pov.name);

  await page.getByLabel('创作要求').fill(`讨论两人的关系 @${author.name}`);
  await page.getByRole('option', { name: new RegExp(`^${author.name}`) }).click();
  await expect(page.getByRole('list', { name: '本次使用的资料与选项' })).toContainText(author.name);
  await expect(page.getByTestId('pov-status')).toContainText(pov.name);
  await page.getByRole('button', { name: `移除引用或选项 角色：${author.name}` }).click();
  await expect(page.getByTestId('pov-status')).toContainText(pov.name);

  await page.getByLabel('创作要求').fill(`讨论两人的关系 @${author.name}`);
  await page.getByRole('option', { name: new RegExp(`^${author.name}`) }).click();
  const characterTurn = await sendAndReadContext(page);
  expect(characterTurn.context).toMatchObject({
    context_version: 2,
    knowledge_mode: 'character',
    viewer_entity_id: pov.id,
  });
  expect(characterTurn.context.source_ids).toContain(`entity:${author.id}`);
  await expect(page.locator('[data-outcome="failed"], [data-outcome="succeeded"]').first()).toBeVisible({
    timeout: 20_000,
  });

  await page.getByLabel('创作要求').fill('讨论两人的关系 /作者');
  await page.getByRole('option', { name: /^知识范围 · 作者/ }).click();
  await expect(page.getByTestId('pov-status')).toContainText('作者');
  await expect(page.getByRole('list', { name: '本次使用的资料与选项' })).toContainText(author.name);
  const switchedBack = await sendAndReadContext(page);
  expect(switchedBack.context).toMatchObject({ context_version: 2, knowledge_mode: 'author' });
  expect(switchedBack.context.viewer_entity_id).toBeFalsy();
  expect(switchedBack.context.source_ids).toEqual([]);
  expect(switchedBack.context.mentioned_references).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ source_id: `entity:${author.id}`, kind: 'character', label: author.name }),
    ]),
  );
});
