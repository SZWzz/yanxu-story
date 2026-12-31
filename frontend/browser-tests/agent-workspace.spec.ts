import { expect, test, type Page } from '@playwright/test';
import { chooseWorkflow } from './composerCommands';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T14: the Agent workspace against the real backend and the built bundle.
 *
 * The properties this task exists to deliver are all about the boundary between a
 * browser and a server that can drop, replay and outlive it: one stream per session,
 * resume from the durable cursor instead of restarting, a provider failure that reads
 * as a failure, and a list filtered by the server rather than by whatever happens to
 * have loaded. None of that is answerable in jsdom, so every case below drives a real
 * turn against `backend.main:app` on a throwaway vault.
 *
 * This vault has no model provider configured, which is the honest state: the Agent
 * must report `provider_unavailable`, never an invented answer. That failure is the
 * subject of two cases below, not an obstacle to them.
 */

let project = '';

// Below `narrowBreakpointPx` the rail auto-collapses and stays collapsed, which would
// make every control in it unreachable for a click. The cases here are about the
// conversation, not about responsive layout (layout.spec.ts owns that).
test.use({ viewport: { width: 1600, height: 900 } });

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

/** Watch the connections a page holds, including the ones it tears down. */
function watchStreams(page: Page) {
  const opened: string[] = [];
  const failed: string[] = [];
  page.on('request', (req) => {
    if (req.url().includes('/events/stream')) opened.push(req.url());
  });
  page.on('requestfailed', (req) => {
    if (req.url().includes('/events/stream')) failed.push(req.url());
  });
  return { opened, failed };
}

async function openWorkspace(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
}

async function createSession(
  request: import('@playwright/test').APIRequestContext,
  title: string,
  authorizationMode?: 'ask' | 'auto',
) {
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title, ...(authorizationMode ? { authorization_mode: authorizationMode } : {}) },
  });
  expect(created.status()).toBe(200);
  return (await created.json()) as { id: string; updated_at: string };
}

/**
 * The rail is server-filtered, so a test narrows it to its own session instead of
 * counting rows other cases may have created in this vault.
 */
async function selectArchiveFilter(page: Page, value: string) {
  const select = page.getByRole('combobox', { name: '任务归档筛选' });
  if (!(await select.isVisible().catch(() => false))) {
    const searchOverlay = page.locator('#sidebar-search-control[aria-hidden="false"]');
    if (await searchOverlay.isVisible().catch(() => false)) {
      await page.locator('#sidebar-search').press('Escape');
      await expect(searchOverlay).toBeHidden();
    }
    await page.getByRole('button', { name: '筛选对话状态', exact: true }).click();
  }
  await select.selectOption(value);
}

async function openSearch(page: Page) {
  if (await page.getByRole('searchbox').isVisible().catch(() => false)) return;
  const expand = page.getByRole('button', { name: '展开对话列表' });
  if ((await expand.count()) > 0 && (await expand.first().isVisible())) {
    await expand.first().click();
  }
  await page.getByRole('button', { name: '搜索对话' }).click();
}

async function selectSession(page: Page, title: string) {
  await openSearch(page);
  await page.getByRole('searchbox').fill(title);
  const row = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await row.getByTestId('sidebar-task-select').click();
  return row;
}

function streamCursor(url: string) {
  return Number(new URL(url, 'http://127.0.0.1').searchParams.get('after') ?? '0');
}

/** One label per case: the vault is shared for the whole run, so rows must not collide. */
function stamp(page: import('@playwright/test').TestInfo) {
  return page.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 14);
}

test('a real turn streams once, fails honestly, and resumes from its cursor', async ({
  page,
  request,
}) => {
  const title = `流式回合 ${stamp(test.info())}`;
  const session = await createSession(request, title);
  await openWorkspace(page);
  const streams = watchStreams(page);

  await selectSession(page, title);
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  expect(streams.opened).toHaveLength(1);
  expect(streams.opened[0]).toContain(`/api/agent/sessions/${session.id}/events/stream`);
  expect(streamCursor(streams.opened[0])).toBe(0);

  const reply = page
    .waitForResponse((res) => res.url().includes('/messages'))
    .catch(() => null);
  await page.getByLabel('创作要求').fill('把结尾改得更冷一点');
  await page.getByRole('button', { name: '发送' }).click();
  // 202: the turn is queued, not answered. The response says what happened.
  expect((await reply)?.status()).toBe(202);
  // The draft clears only because the server accepted the turn.
  await expect(page.getByLabel('创作要求')).toHaveValue('');

  // The server's own durable events drive the screen: queued → started → plan →
  // run_failed. Nothing here waits for a model that does not exist.
  await expect(page.getByTestId('turn-outcome-card').getByText('失败', { exact: true })).toBeVisible();
  await page.getByText('错误诊断', { exact: true }).click();
  await expect(page.getByText('provider_unavailable')).toBeVisible();
  await expect(page.getByText('把结尾改得更冷一点')).toBeVisible();
  // An offline provider must not produce an answer that looks like an answer.
  await expect(page.getByText('Agent', { exact: true })).toHaveCount(0);
  const turns = await page.locator('li[data-turn]').count();
  expect(turns).toBe(1);

  // A reload is a fresh browser with the same server. It has to continue from the
  // sequence already reached, and the transcript must not double up.
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await selectSession(page, title);
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  expect(streams.opened).toHaveLength(2);
  expect(streamCursor(streams.opened[1])).toBeGreaterThan(0);
  await page.getByText('错误诊断', { exact: true }).click();
  await expect(page.getByText('provider_unavailable')).toBeVisible();
  await expect(page.locator('li[data-turn]')).toHaveCount(turns);
});

test('switching tasks holds exactly one stream and stops using the previous one', async ({
  page,
  request,
}) => {
  const tag = `切换任务 ${stamp(test.info())}`;
  await createSession(request, `${tag} A`);
  await createSession(request, `${tag} B`);
  await openWorkspace(page);
  const streams = watchStreams(page);

  await selectSession(page, `${tag} A`);
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  const firstStream = streams.opened[0];
  expect(streams.opened).toHaveLength(1);

  await selectSession(page, `${tag} B`);
  await expect(page.getByTestId('stream-status')).toContainText('已连接');
  await expect.poll(() => streams.opened.length).toBe(2);
  expect(streams.opened[1]).not.toBe(firstStream);
  // The old connection is closed rather than parked in the background, where it would
  // keep writing into a session the author has left.
  await expect.poll(() => streams.failed).toContain(firstStream);
  // Neither transcript carries the other's content: both sessions are empty here.
  await expect(page.locator('li[data-turn]')).toHaveCount(0);
});

test('the authorization mode is a value on the wire, not a label', async ({ page, request }) => {
  const title = `授权模式 ${stamp(test.info())}`;
  await createSession(request, title, 'ask');
  await openWorkspace(page);
  await selectSession(page, title);

  const patch = page.waitForResponse(
    (response) => response.url().includes('/authorization') && response.request().method() === 'PATCH',
  );
  await page.getByTestId('authorization-mode-trigger').click();
  await page.getByRole('dialog', { name: '授权模式' }).getByText('帮我批准', { exact: true }).click();
  const response = await patch;
  expect(response.status()).toBe(200);
  expect(response.request().method()).toBe('PATCH');
  expect(response.request().postDataJSON()).toEqual({ authorization_mode: 'auto' });

  const body = await (
    await request.get(`/api/agent/sessions/${(await searchSessionId(request, title))}?project_id=${project}`)
  ).json();
  expect(body.session.authorization_mode).toBe('auto');

  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await selectSession(page, title);
  await expect(page.getByTestId('authorization-mode-trigger')).toHaveAttribute('aria-label', '授权模式：帮我批准');
});

async function searchSessionId(
  request: import('@playwright/test').APIRequestContext,
  title: string,
) {
  const page = await (
    await request.get(`/api/agent/sessions?project_id=${project}&search=${encodeURIComponent(title)}&limit=1`)
  ).json();
  expect(page.sessions).toHaveLength(1);
  return page.sessions[0].id as string;
}

test('search and archive are the server’s filter, not a local hide', async ({ page, request }) => {
  const tag = `检索归档 ${stamp(test.info())}`;
  const wanted = await createSession(request, `${tag} 需要找到`);
  await createSession(request, `${tag} 另一条`);
  await openWorkspace(page);

  // Everything stays scoped to this case's own tag: the vault is shared for the
  // whole run, and the rail is the server's list, not a private one.
  const listed = page.waitForRequest(
    (req) => req.url().includes('/api/agent/sessions?') && req.url().includes('search='),
  );
  await openSearch(page);
  await page.getByRole('searchbox').fill(tag);
  const sent = await listed;
  expect(decodeURIComponent(sent.url())).toContain(`search=${tag}`);
  await expect(page.locator('#sidebar-task-list li')).toHaveCount(2);

  // Archive it the way the app does — bound to the version it rendered.
  const archived = await request.patch(
    `/api/agent/sessions/${wanted.id}?project_id=${project}`,
    { data: { archived: true, expected_updated_at: wanted.updated_at } },
  );
  expect(archived.status()).toBe(200);

  const scoped = page.waitForRequest((req) => req.url().includes('archive=archived'));
  await selectArchiveFilter(page, 'archived');
  expect(decodeURIComponent((await scoped).url())).toContain(`search=${tag}`);
  await expect(page.locator('#sidebar-task-list li')).toHaveCount(1);
  await expect(
    page.locator('#sidebar-task-list li').filter({ hasText: '需要找到' }).first(),
  ).toContainText('已归档');
});

test('the conversation group collapses and archived conversations can be restored or deleted', async ({ page, request }) => {
  const title = `可管理对话 ${stamp(test.info())}`;
  const created = await createSession(request, title);
  await openWorkspace(page);

  await page.getByRole('button', { name: '折叠任务侧栏', exact: true }).click();
  await expect(page.getByRole('button', { name: '展开任务侧栏', exact: true })).toBeVisible();
  await expect(page.getByRole('searchbox')).toBeHidden();
  await page.getByRole('button', { name: '展开任务侧栏', exact: true }).click();

  const activeRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(activeRow).toHaveCount(1);
  await activeRow.getByRole('button', { name: '更多对话操作' }).click();
  await page.getByRole('menuitem', { name: '归档对话' }).click();
  await expect(activeRow).toHaveCount(0);
  await selectArchiveFilter(page, 'archived');

  let archivedRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(archivedRow).toHaveCount(1);
  await archivedRow.getByRole('button', { name: '更多对话操作' }).click();
  await page.getByRole('menuitem', { name: '移出归档' }).click();
  await expect(archivedRow).toHaveCount(0);

  await selectArchiveFilter(page, 'active');
  const restoredRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await restoredRow.getByRole('button', { name: '更多对话操作' }).click();
  await page.getByRole('menuitem', { name: '归档对话' }).click();
  await page.getByRole('combobox', { name: '任务归档筛选' }).selectOption('archived');

  archivedRow = page.locator('#sidebar-task-list li').filter({ hasText: title });
  await expect(archivedRow).toHaveCount(1);
  await archivedRow.getByRole('button', { name: '更多对话操作' }).click();
  await page.getByRole('menuitem', { name: '删除对话' }).click();
  await expect(page.getByRole('alertdialog', { name: '删除对话？' })).toContainText('此操作无法撤销');
  await page.getByRole('button', { name: '取消' }).click();
  expect((await request.get(`/api/agent/sessions/${created.id}?project_id=${project}`)).status()).toBe(200);

  await archivedRow.getByRole('button', { name: '更多对话操作' }).click();
  await page.getByRole('menuitem', { name: '删除对话' }).click();
  const deletion = page.waitForResponse(
    (response) => response.url().includes(`/api/agent/sessions/${created.id}`) && response.request().method() === 'DELETE',
  );
  await page.getByRole('button', { name: '永久删除对话' }).click();
  expect((await deletion).status()).toBe(204);
  await expect(archivedRow).toHaveCount(0);
  expect((await request.get(`/api/agent/sessions/${created.id}?project_id=${project}`)).status()).toBe(404);
});

test('the chosen workflow is sent and becomes part of the turn record', async ({
  page,
  request,
}) => {
  const title = `任务类型 ${stamp(test.info())}`;
  const session = await createSession(request, title);
  await openWorkspace(page);
  await selectSession(page, title);
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  const accepted = page
    .waitForResponse(
      (response) => response.url().includes('/messages') && response.request().method() === 'POST',
      { timeout: 5_000 },
    )
    .catch(() => null);
  await chooseWorkflow(page, '审校并修订章节');
  await page.getByLabel('创作要求').fill('检查这一章的伏笔是否矛盾');
  await page.getByRole('button', { name: '发送' }).click();
  const response = await accepted;
  expect(response).not.toBeNull();
  expect(response?.status()).toBe(202);
  expect((response?.request().postDataJSON() ?? {}).workflow).toBe('continuity_check');
  const requestId = String(response!.request().postDataJSON().request_id);
  await expect.poll(async () => {
    const prepared = await request.get(`/api/agent/sessions/${session.id}/submissions/${encodeURIComponent(requestId)}?project_id=${project}`);
    const state = await prepared.json() as { turn?: { context?: Record<string, unknown> } };
    return state.turn?.context?.workflow;
  }, { timeout: 10_000 }).toBe('continuity_check');

  // The server's own turn record is the truth: a reload must still be able to say what
  // this turn was asked to do, which is what makes the history readable again.
  const timeline = await request.get(`/api/agent/sessions/${session.id}?project_id=${project}`);
  expect(timeline.status()).toBe(200);
  const turns = (await timeline.json()).turns as Array<{ context?: Record<string, unknown> }>;
  expect(turns[0]?.context?.workflow).toBe('continuity_check');
  expect(turns[0]?.context?.text).toBeUndefined();
});

test('an unreachable task list reads as failed, not as an empty project', async ({ page }) => {
  await page.route(
    (url) => url.pathname === '/api/agent/sessions',
    (route) => route.abort('failed'),
  );
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await expect(page.getByRole('alert')).toContainText('任务列表读取失败');
  await expect(page.getByText('还没有创作任务')).toHaveCount(0);
});
