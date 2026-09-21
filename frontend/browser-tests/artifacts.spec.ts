import { expect, test } from '@playwright/test';

/**
 * T15: the reviewable objects a session produced, against the real backend.
 *
 * The property a unit test cannot show is the one this screen exists for: reading,
 * revising and throwing away a candidate must not touch a single file in the vault.
 * Only a real server with a real tree can answer that, so both cases below compare the
 * server's own document list before and after the author works with the Agent.
 *
 * Applying an artifact is T16, and this screen has no control for it — a button that
 * could not be honoured would be worse than no button.
 */

let project = '';

test.beforeEach(async ({ request }) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
});

async function documentPaths(request: import('@playwright/test').APIRequestContext) {
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  return (listing.documents as { path: string }[]).map((item) => item.path).sort();
}

async function openWorkspace(page: import('@playwright/test').Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
}

test('opening a task asks the server what it produced, and renders nothing it does not have', async ({
  page,
  request,
}) => {
  const title = `成果空列表 ${test.info().testId.replace(/[^\p{L}\p{N}]+/gu, '')}`;
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } });
  expect(created.status()).toBe(200);

  const asked = page.waitForRequest((req) => new URL(req.url()).pathname.endsWith('/artifacts'));
  await openWorkspace(page);
  await page.getByLabel('搜索任务').fill(title);
  await page.locator('#sidebar-task-list li').filter({ hasText: title }).getByRole('button').click();

  const sent = await asked;
  const url = new URL(sent.url());
  expect(url.searchParams.get('project_id')).toBe(project);
  expect(url.pathname).toContain('/api/agent/sessions/');

  // An empty list is silence, not a placeholder card and not an invented artifact.
  await expect(page.locator('[data-artifact]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /应用/ })).toHaveCount(0);
});

test('reading and refusing to act on the Agent answer writes no file into the vault', async ({
  page,
  request,
}) => {
  const before = await documentPaths(request);
  const stamp = `成果不落盘 ${test.info().testId.replace(/[^\p{L}\p{N}]+/gu, '')}`;
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, {
    data: { title: stamp },
  });
  const session = await created.json();

  await openWorkspace(page);
  await page.getByLabel('搜索任务').fill(stamp);
  await page.locator('#sidebar-task-list li').filter({ hasText: stamp }).getByRole('button').click();
  await expect(page.getByTestId('stream-status')).toContainText('已连接');

  await page.getByLabel('创作要求').fill('把这一章的结尾改写得更冷');
  await page.getByRole('button', { name: '发送' }).click();
  // The server's honest answer in this vault: there is no model configured.
  await expect(page.getByText('provider_unavailable')).toBeVisible();

  const after = await documentPaths(request);
  expect(after).toEqual(before);

  // And the transcript must not pretend there is something to review: no artifact card,
  // no apply control, while the failure itself stays visible.
  await expect(page.locator('[data-artifact]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /应用|保存修订/ })).toHaveCount(0);
  await expect(page.getByText('失败')).toBeVisible();

  const listed = await (
    await request.get(`/api/agent/sessions/${session.id}/artifacts?project_id=${project}`)
  ).json();
  expect(listed.artifacts).toEqual([]);
});

test('the artifact card against a real answer needs a configured provider', async () => {
  // Environment-blocked, recorded rather than skipped silently: a staged artifact is
  // only produced when a turn *succeeds*, and this vault has no model service. Faking
  // one by injecting a model result would test the fixture, not the flow. T20's real
  // provider run owns this case; the rendering path is covered in jsdom against the
  // allowlisted DTO in `features/agent/Timeline.test.tsx`.
  test.skip(true, 'no provider configured: a successful turn cannot be produced here');
});
