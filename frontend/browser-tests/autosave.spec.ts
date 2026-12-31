import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T12: the save path against the real backend and the built bundle.
 *
 * The property this task exists for — a response that arrives after the author
 * kept typing must never mark the newer input as saved — can only be shown by
 * holding a real request open. Everything below is a real PUT to a real vault in
 * a temp directory, read back through the API afterwards.
 */

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
});

async function seed(
  request: import('@playwright/test').APIRequestContext,
  label: string,
  content: string,
) {
  const name = `${label}-${stamp}`;
  const created = await request.post(
    `/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`,
    { data: { content, if_absent: true, operation_id: `pw-as-${stamp}` } },
  );
  expect(created.status()).toBe(200);
  return name;
}

async function openDocument(page: import('@playwright/test').Page, name: string) {
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();
  return editor;
}

async function serverContent(request: import('@playwright/test').APIRequestContext, name: string) {
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  const record = listing.documents.find((item: { path: string }) => item.path === `${name}.md`);
  const read = await (
    await request.get(`/api/documents/${record.document_id}?project_id=${project}&include=content`)
  ).json();
  return read.document.content as string;
}

async function writeFromOutside(
  request: import('@playwright/test').APIRequestContext,
  name: string,
  content: string,
  operation: string,
) {
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  const record = listing.documents.find((item: { path: string }) => item.path === `${name}.md`);
  const current = await (
    await request.get(`/api/documents/${record.document_id}?project_id=${project}`)
  ).json();
  const saved = await request.put(
    `/api/documents/${record.document_id}/content?project_id=${project}`,
    {
      data: {
        content,
        expected_fingerprint: current.document.content_fingerprint,
        operation_id: operation,
      },
    },
  );
  expect(saved.status()).toBe(200);
}

test('保存还在路上时继续输入，旧响应不会把新内容标成已保存', async ({ page, request }) => {
  const name = await seed(request, '迟到', '初始正文\n');
  const editor = await openDocument(page, name);

  let release: () => void = () => {};
  let held = false;
  // The URL carries a query string, so the matcher has to allow for it: a glob that
  // stops at `/content` never matches and the write is not held at all.
  await page.route(/\/api\/documents\/[^/]+\/content\?/, async (route) => {
    // Only the first write waits; the follow-up must go through on its own.
    if (route.request().method() === 'PUT' && !held) {
      held = true;
      await new Promise<void>((resolve) => (release = resolve));
    }
    await route.continue();
  });

  await editor.click();
  await page.keyboard.press('Meta+ArrowDown');
  await page.keyboard.type('第一段写完');
  await expect(page.getByRole('status').filter({ hasText: '保存中' })).toBeVisible();

  // The author keeps typing while that request is still open.
  await page.keyboard.type('，然后继续写');
  release();

  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible({
    timeout: 10_000,
  });
  const final = await serverContent(request, name);
  expect(final).toBe('初始正文\n第一段写完，然后继续写');
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toHaveCount(0);
});

test('断网时草稿保留，重新联网后自动写完', async ({ page, context, request }) => {
  const name = await seed(request, '断网', '离线前的正文\n');
  const editor = await openDocument(page, name);
  await editor.click();
  await page.keyboard.press('Meta+ArrowDown');

  await context.setOffline(true);
  await page.keyboard.type('离线写的三段字');
  await expect(page.getByRole('status').filter({ hasText: '断线重试中' })).toBeVisible({ timeout: 15_000 });
  // The buffer still holds the work, and the tab still says it is unsaved.
  await expect(editor).toContainText('离线写的三段字');

  await context.setOffline(false);
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible({
    timeout: 30_000,
  });
  expect(await serverContent(request, name)).toContain('离线写的三段字');
});

test('外部改过这个文件且本地未保存时，两版并存并交给作者决定', async ({ page, request }) => {
  const name = await seed(request, '外部', '服务器第一版\n');
  let puts = 0;
  // Counting attempts is the only way to see a pause: an unpaused write against a
  // stale fingerprint is refused by the server and leaves the file untouched, which
  // looks identical from the file's side.
  await page.route(/\/api\/documents\/[^/]+\/content\?/, async (route) => {
    if (route.request().method() === 'PUT') puts += 1;
    await route.continue();
  });
  const editor = await openDocument(page, name);
  await editor.click();
  await page.keyboard.press('Meta+ArrowDown');
  await page.keyboard.type('（已经存下来的一段');
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible({ timeout: 10_000 });

  // A second, unsaved edit arms a new debounce; then the file changes underneath us.
  await page.keyboard.type('，还没存的一段');
  await writeFromOutside(request, name, '服务器第二版（Agent 写的）\n', `pw-as-outside-${stamp}`);
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));

  const alert = page.getByRole('alert', { name: '已保存版本已变化' });
  await expect(alert).toBeVisible();
  await expect(editor).toContainText('还没存的一段');
  expect(await serverContent(request, name)).toContain('Agent 写的');

  // Autosave is paused while the author decides: two debounce windows go by with no
  // write attempt at all — not even one that the server would refuse.
  const attemptsBefore = puts;
  await page.waitForTimeout(2_200);
  // What this pins is the outcome the author sees: while the decision is on screen,
  // nothing goes out. Which layer stops it (the dock's pause or the machine's own
  // conflict state) is covered separately in src/shell/useAutosave.test.tsx — both
  // blockers hold on their own, so removing one here still passes.
  expect(puts).toBe(attemptsBefore);
  expect(await serverContent(request, name)).toContain('Agent 写的');

  await alert.getByRole('button', { name: '比较两版' }).click();
  await expect(page.getByTestId('draft-diff-viewer').getByText('你的草稿', { exact: true })).toBeVisible();
  await expect(page.getByText('已保存版本', { exact: true })).toBeVisible();

  await alert.getByRole('button', { name: '采用已保存版本' }).click();
  await expect(editor).toHaveText('服务器第二版（Agent 写的）');
  await expect(page.getByRole('alert', { name: '已保存版本已变化' })).toHaveCount(0);
});

test('本地没有未保存内容时，外部变化直接吸收而不打扰', async ({ page, request }) => {
  const name = await seed(request, '干净吸收', '第一版\n');
  const editor = await openDocument(page, name);
  await writeFromOutside(request, name, '第二版（外部）\n', `pw-as-clean-${stamp}`);
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));

  await expect(editor).toHaveText('第二版（外部）');
  await expect(page.getByRole('alert', { name: '已保存版本已变化' })).toHaveCount(0);
});

test('保留我的这一版后，重新按新版本写回服务器', async ({ page, request }) => {
  const name = await seed(request, '保留本地', '服务器第一版\n');
  const editor = await openDocument(page, name);
  await editor.click();
  await page.keyboard.press('Meta+ArrowDown');
  await page.keyboard.type('（本地这版才说完');
  await writeFromOutside(request, name, '服务器第二版\n', `pw-as-keep-outside-${stamp}`);
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));

  const alert = page.getByRole('alert', { name: '已保存版本已变化' });
  await expect(alert).toBeVisible();
  await alert.getByRole('button', { name: '保留我的并重新保存' }).click();

  // The author's text wins, and the write that follows is a CAS against the version
  // that is actually on disk — not a blind overwrite.
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible({
    timeout: 15_000,
  });
  expect(await serverContent(request, name)).toContain('本地这版才说完');
});

test('作者手改章节正文：真的写进去，章节版本也多了一行', async ({ page, request }) => {
  // T17 第 3 步的链路证明。此前这条路由对章节文件直接回答 409
  // `chapter_write_requires_revision`，而编辑器的唯一写路径就是它 —— 于是"作者改不动
  // 自己的章节"。现在写可以发生，而更强的性质是版本链必须动。
  const name = await seed(request, '手改章节', '# 第一章\n');
  const chapter = (
    await (
      await request.post(`/api/story/chapters?project_id=${project}`, {
        data: { title: '第一章', note_path: `${name}.md`, content: '# 第一章\n' },
      })
    ).json()
  ) as { id: string };
  const revisions = async () => {
    const response = await request.get(
      `/api/story/chapters/${chapter.id}/revisions?project_id=${project}`,
    );
    expect(response.status()).toBe(200);
    return ((await response.json()).revisions ?? []) as unknown[];
  };
  const before = await revisions();

  const editor = await openDocument(page, name);
  await editor.click();
  await page.keyboard.press('Meta+ArrowDown');
  await page.keyboard.type('\n作者在编辑器里补的一段。\n');
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible({
    timeout: 15_000,
  });

  expect(await serverContent(request, name)).toContain('作者在编辑器里补的一段');
  expect((await revisions()).length).toBe(before.length + 1);
});
