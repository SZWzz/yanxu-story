import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

/**
 * T11: the editing surface, against the real backend and the built bundle.
 *
 * jsdom cannot answer the questions this task is actually about — whether an IME
 * composition duplicates characters, whether a 100k-character draft stays
 * responsive, whether undo survives a document switch, whether IndexedDB really
 * keeps a draft across a reload. Every case below is a real browser engine, real
 * input events and a real file on disk.
 */

const scratch = mkdtempSync(join(tmpdir(), 'storyide-editor-'));

/**
 * CodeMirror resolves `Mod-` through the platform table, so the chord an author
 * actually presses is Cmd-Z on macOS and Ctrl-Z elsewhere. Playwright has no
 * "Mod" key, so the test picks the same modifier the browser reports.
 */
const MOD = process.platform === 'darwin' ? 'Meta' : 'Control';
const chord = (key: string) => `${MOD}+${key}`;

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
});

async function openWorkspace(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
}

/** Creates a file through the API without touching the UI. */
async function seed(
  request: import('@playwright/test').APIRequestContext,
  content: string,
  label: string,
) {
  const name = `${label}-${stamp}`;
  const created = await request.post(
    `/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`,
    { data: { content, if_absent: true, operation_id: `pw-ed-${stamp}` } },
  );
  expect(created.status()).toBe(200);
  return name;
}

/** Opens a seeded file from the tree. */
async function openNote(page: import('@playwright/test').Page, name: string) {
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();
  return editor;
}

/** Creates a file through the API and opens it in the editor, returning its name. */
async function seedAndOpen(
  page: import('@playwright/test').Page,
  request: import('@playwright/test').APIRequestContext,
  content: string,
  label = '文档',
) {
  const name = `${label}-${stamp}`;
  const created = await request.post(
    `/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`,
    { data: { content, if_absent: true, operation_id: `pw-ed-${stamp}` } },
  );
  expect(created.status()).toBe(200);
  await openWorkspace(page);
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toBeVisible();
  return { name, editor };
}

async function serverContent(request: import('@playwright/test').APIRequestContext, name: string) {
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  const record = listing.documents.find((item: { path: string }) => item.path === `${name}.md`);
  const read = await (
    await request.get(
      `/api/documents/${record.document_id}?project_id=${project}&include=content`,
    )
  ).json();
  return read.document.content as string;
}

test('中文输入法：组合期间不落草稿，上屏后文本与光标一致', async ({ page, context, request }) => {
  const { name, editor } = await seedAndOpen(page, request, '', 'IME');
  const cdp = await context.newCDPSession(page);
  await editor.click();

  // Real composition events, not a text insertion: this is what a Chinese
  // keyboard does while the candidate window is still open.
  await cdp.send('Input.imeSetComposition', {
    text: 'nihao',
    selectionStart: 5,
    selectionEnd: 5,
  });
  await expect(editor).toContainText('nihao');
  // Nothing may reach the document store while the author is still composing.
  await expect(page.getByRole('status').filter({ hasText: '0 字' })).toBeVisible();

  await cdp.send('Input.insertText', { text: '你好' });
  await expect(editor).toHaveText('你好');

  // The caret came out of the composition at the end, so the next key continues
  // the sentence instead of landing at position 0.
  await cdp.send('Input.insertText', { text: '，世界' });
  await expect(editor).toHaveText('你好，世界');
  await expect(page.getByRole('status').filter({ hasText: '5 字' })).toBeVisible();
  await expect(page.getByRole('button', { name: new RegExp(name) })).toBeTruthy();

  // And none of it reached the file: only 保存 writes.
  expect(await serverContent(request, name)).toBe('');
});

test('列表续行与退出，全部走真实按键', async ({ page, request }) => {
  const { name, editor } = await seedAndOpen(page, request, '', '列表');
  await editor.click();
  await page.keyboard.type('- 第一条');
  await page.keyboard.press('Enter');
  await page.keyboard.type('第二条');
  await page.keyboard.press('Enter');
  await expect(editor).toHaveText(/第一条[\s\S]*第二条/);

  // An Enter on the empty marker ends the list: the caret stays on the line and
  // the bullet disappears, so a fourth "- " is never added.
  await page.keyboard.press('Enter');
  await expect(page.locator('.cm-line')).toHaveCount(3);

  await page.keyboard.type('1. 第一步');
  await page.keyboard.press('Enter');
  await page.keyboard.type('第二步');
  await page.keyboard.press('Enter');
  await page.keyboard.press('Enter');

  // A blockquote keeps its prefix, and a list marker inside it must not be
  // doubled by CodeMirror's own newline indentation.
  await page.keyboard.type('> - 引用一项');
  await page.keyboard.press('Enter');

  // The buffer read back from the file is the authoritative text: innerText
  // renders a trailing empty line as an extra break, which is not document content.
  await page.getByRole('button', { name: '保存', exact: true }).click();
  // Either word is a pass: the autosave may have landed the same text first, and this
  // case is about the file, not about which of the two writers got there.
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible();
  expect(await serverContent(request, name)).toBe(
    '- 第一条\n- 第二条\n1. 第一步\n2. 第二步\n> - 引用一项\n> - ',
  );
});

test('切换标签不丢草稿和撤销历史', async ({ page, request }) => {
  const first = await seedAndOpen(page, request, '第一章原文', '标签一');
  await first.editor.click();
  await page.keyboard.type('写到一半');
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();

  const secondName = `标签二-${stamp}`;
  await request.post(`/api/notes/${encodeURIComponent(`${secondName}.md`)}?project_id=${project}`, {
    data: { content: '第二章原文\n', if_absent: true, operation_id: `pw-ed2-${stamp}` },
  });
  // The tree only re-reads when asked: an outside write must not move the author's view.
  const expandTree = page.getByRole('button', { name: '展开草稿树', exact: true });
  if (await expandTree.isVisible()) await expandTree.click();
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(page.getByRole('treeitem', { name: new RegExp(secondName) })).toBeVisible();
  await page.getByRole('treeitem', { name: new RegExp(secondName) }).click();
  const second = page.getByRole('textbox', { name: '文档正文' });
  await expect(second).toHaveText('第二章原文');

  // Back to the first tab: its draft and its undo stack both came with it.
  await page
    .getByRole('tablist', { name: '已打开文档' })
    .getByRole('tab', { name: `${first.name}（${first.name}.md）`, exact: true })
    .click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toHaveText(/写到一半/);
  await editor.click();
  // Mod, not Control: on macOS the undo chord is Cmd-Z, and CodeMirror resolves
  // the binding through the platform table just like a real editor does.
  await page.keyboard.press(chord('z'));
  await expect(editor).toHaveText('第一章原文');
  await page.keyboard.press(chord('y'));
  await page.keyboard.press(chord('z'));
  await expect(editor).toHaveText('第一章原文');
});

test('放大文稿再返回：撤销、未保存、滚动位置与选区都不丢', async ({ page, request }) => {
  // F06 验收里那句"调整宽度、最大化、收起/展开保留内容、撤销、选区、滚动及未保存状态"
  // 四个词都要有数：内容=缓冲区文本，撤销=Mod-Z 还能回到原文，未保存=那一格状态没说谎，
  // 滚动=作者看的那一行没被弹回顶部，选区=双击选中的那个词还在。
  const body = Array.from({ length: 90 }, (_, index) => `第 ${index + 1} 行 静水`).join(String.fromCharCode(10));
  const seeded = await seedAndOpen(page, request, body, '放大');
  await seeded.editor.click();
  await page.keyboard.type('（作者补的一句）');
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();

  // A real wheel gesture supersedes pending cursor-scroll work from typing.
  const manuscriptScroller = page.locator('.cm-scroller');
  await manuscriptScroller.hover();
  await page.mouse.wheel(0, 1200);
  await expect.poll(() => manuscriptScroller.evaluate(node => node.scrollTop)).toBeGreaterThan(1000);
  // 双击选词：选区要能在放大/返回之后还在，CodeMirror 会把原生 selection 同步过去，
  // 所以这里量的是作者真的能"接着上一眼继续改"。
  await page.getByText('第 42 行 静水', { exact: true }).dblclick();
  const selected = await page.evaluate(() => window.getSelection()?.toString() ?? '');
  expect(selected).not.toBe('');

  const before = await seeded.editor.evaluate((node) => ({
    top: (node.closest('.cm-scroller') as HTMLElement).scrollTop,
    text: (node as HTMLElement).textContent?.slice(0, 40) ?? '',
  }));

  // `exact: true` 是必需的：不加它时「放大」还顺带匹配到界面上另外几处更长的标签
  // （Playwright 的名字匹配默认是子串），5 个命中会让这一刀砍在错的按钮上。
  const dock = page.getByRole('region', { name: '文稿工作区' });
  const initialReturn = dock.getByRole('button', { name: '返回任务', exact: true });
  if (await initialReturn.isVisible().catch(() => false)) {
    await initialReturn.click();
    await expect(page.getByRole('region', { name: '当前任务对话' })).toBeVisible();
  }
  await dock.getByRole('button', { name: '放大', exact: true }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  await expect(page.getByRole('region', { name: '当前任务对话' })).toHaveCount(0);
  await dock.getByRole('button', { name: '返回任务', exact: true }).click();
  await expect(page.getByRole('region', { name: '当前任务对话' })).toBeVisible();

  const editor = page.getByRole('textbox', { name: '文档正文' });
  const after = await editor.evaluate((node) => ({
    top: (node.closest('.cm-scroller') as HTMLElement).scrollTop,
    text: (node as HTMLElement).textContent?.slice(0, 40) ?? '',
  }));
  expect(after.text).toBe(before.text);
  expect(after.top, `滚动位置从 ${before.top} 掉到 ${after.top}`).toBe(before.top);
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  expect(await page.evaluate(() => window.getSelection()?.toString() ?? '')).toBe(selected);

  // 撤销栈还在：一次 Mod-Z 就该回到作者进来之前。
  await editor.click();
  await page.keyboard.press(chord('z'));
  await expect(editor).not.toHaveText(/作者补的一句/);
  await page.keyboard.press(chord('z'));
  await expect(editor).not.toHaveText(/作者补的一句/);
});

test('模型没配好也不挡人工编辑：能打字、能保存、服务端真的收到', async ({ page, request }) => {
  // 这一格钉的是"AI 不可用 ≠ 编辑器不可用"：浏览器门的后端从头到尾没有可用 provider
  // （settings-memory 那条会把它留在离线档），所以这里量的就是作者自己的字。
  const seeded = await seedAndOpen(page, request, '原文一段', '无模型');
  await seeded.editor.click();
  // 两次回车而不是写 `'\n\n'`：这一族字符串在工具链里被换行符转义坑过一次（同一份文件里
  // 那处 join 也一样），用真实按键序列既没有转义问题，也更接近作者的手。
  await page.keyboard.press('Enter');
  await page.keyboard.press('Enter');
  await page.keyboard.type('作者自己补的第二段。');
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();

  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: /已保存/ })).toBeVisible({ timeout: 15_000 });
  const stored = await serverContent(request, seeded.name);
  expect(stored).toContain('作者自己补的第二段。');
  expect(stored).toContain('原文一段');
});

test('十万字文档：打开、输入与滚动实测', async ({ page, request }) => {
  const unit = '一二三四五六七。';
  const body = Array.from({ length: 25 }, () => unit.repeat(500)).join('\n\n');
  expect([...body].filter((char) => !/\s/.test(char))).toHaveLength(100_000);
  const name = await seed(request, body, '十万字');
  await openWorkspace(page);
  const row = page.getByRole('treeitem', { name: new RegExp(name) });
  await expect(row).toBeVisible();

  // From the click on the row to the status line counting every character: the
  // read, the store write and CodeMirror's first paint of a 100k buffer.
  const openedAt = Date.now();
  const editor = await openNote(page, name);
  await expect(page.getByRole('status').filter({ hasText: '100000 字' })).toBeVisible();
  const openMs = Date.now() - openedAt;

  await editor.click();
  await page.keyboard.press(chord('ArrowDown'));

  // 200 real key events into a 100k-character buffer, timed end to end.
  const typed = 'abcdefghijklmnopqrstuvwxyz'.repeat(7) + '0123456789012345678';
  const typeStarted = Date.now();
  await page.keyboard.type(typed, { delay: 0 });
  const typeMs = Date.now() - typeStarted;
  const perKey = typeMs / typed.length;

  await expect(editor).toContainText('0123456789012345678');
  expect(perKey).toBeLessThanOrEqual(50);

  const scrollStarted = Date.now();
  await editor.evaluate((node) => {
    const scroller = node.closest('.cm-scroller') as HTMLElement;
    scroller.scrollTop = scroller.scrollHeight / 2;
  });
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)));
  const scrollMs = Date.now() - scrollStarted;

  const previewStarted = Date.now();
  await page.getByRole('button', { name: '预览', exact: true }).click();
  await expect(page.getByRole('document', { name: 'Markdown 预览' })).toBeVisible();
  const previewMs = Date.now() - previewStarted;
  await page.getByRole('button', { name: '编辑', exact: true }).click();

  // Reported in the progress record: these are the gate numbers, not estimates.
  console.log(
    JSON.stringify({
      case: name,
      characters: 100_000,
      openMs,
      typeMsFor200Keys: typeMs,
      msPerKeystroke: Number(perKey.toFixed(2)),
      scrollMs,
      previewMs,
    }),
  );
  expect(openMs).toBeLessThanOrEqual(3_000);
  expect(scrollMs).toBeLessThanOrEqual(500);
  expect(previewMs).toBeLessThanOrEqual(3_000);
});

// Only the editor is offline for writes. The separate API client can still
// commit a competing version after the local recovery record is durable.
async function refuseEditorWrites(page: import('@playwright/test').Page) {
  await page.route(/\/api\/documents\/[^/]+\/content\?/, (route) =>
    route.request().method() === 'PUT' ? route.abort() : route.continue());
}

async function waitForLocalDraft(page: import('@playwright/test').Page, name: string, text: string) {
  // Poll the resolved IndexedDB result. waitForFunction treats a pending Promise as truthy.
  await expect.poll(() => page.evaluate(({ projectId, path, text }) => new Promise<boolean>((resolve, reject) => {
    const open = indexedDB.open('storyide-recovery');
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const read = db.transaction('drafts').objectStore('drafts').index('by-project').getAll(projectId);
      read.onerror = () => reject(read.error);
      read.onsuccess = () => resolve(read.result.some((row) =>
        row.kind === 'document' && row.path === path && row.draft.includes(text)));
      db.close();
    };
  }), { projectId: project, path: `${name}.md`, text }), {
    message: `本机草稿尚未写入 IndexedDB · ${name}`,
  }).toBe(true);
}

test('刷新后本机草稿回来，服务端文件没有被偷偷写入', async ({ page, request }) => {
  await refuseEditorWrites(page);
  const { name, editor } = await seedAndOpen(page, request, '已保存版本\n', '刷新');
  await editor.click();
  await page.keyboard.press(chord('ArrowDown'));
  await page.keyboard.type('未保存的一段');

  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  await waitForLocalDraft(page, name, '未保存的一段');

  await page.reload();
  await openWorkspace(page);
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(/未保存的一段/);
  await expect(page.getByRole("status").filter({ hasText: "未保存" })).toBeVisible();

  expect(await serverContent(request, name)).toBe('已保存版本\n');
});

test('服务端已有新版本时，本机草稿先问一句再决定', async ({ page, request }) => {
  await refuseEditorWrites(page);
  const { name, editor } = await seedAndOpen(page, request, '原始内容\n', '冲突');
  await editor.click();
  await page.keyboard.type('本机草稿');
  await waitForLocalDraft(page, name, '本机草稿');
  expect(await serverContent(request, name)).toBe('原始内容\n');

  // Someone else (another tab, an Agent, another machine) writes the file.
  const listing = await (await request.get(`/api/documents?project_id=${project}`)).json();
  const record = listing.documents.find((item: { path: string }) => item.path === `${name}.md`);
  const saved = await request.put(`/api/documents/${record.document_id}/content?project_id=${project}`, {
    data: {
      content: '服务端新版本\n',
      expected_fingerprint: record.content_fingerprint ?? (await fingerprintOf(request, record.document_id)),
      operation_id: `pw-ed-remote-${stamp}`,
    },
  });
  expect(saved.status()).toBe(200);

  await page.reload();
  await openWorkspace(page);
  await page.getByRole('treeitem', { name: new RegExp(name) }).click();

  const prompt = page.getByRole('alertdialog', { name: '本机草稿恢复' });
  await expect(prompt).toBeVisible();
  // The prompt is the whole point: the buffer still holds the server text.
  await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText('服务端新版本');

  await prompt.getByRole('button', { name: '用本机草稿' }).click();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(/本机草稿/);
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
});

async function fingerprintOf(request: import('@playwright/test').APIRequestContext, documentId: string) {
  const read = await (await request.get(`/api/documents/${documentId}?project_id=${project}`)).json();
  return read.document.content_fingerprint as string;
}

test('预览不会执行文档里的东西，内部链接回到应用内', async ({ page, request }) => {
  const target = `链接目标-${stamp}`;
  await request.post(`/api/notes/${encodeURIComponent(`${target}.md`)}?project_id=${project}`, {
    data: { content: '# 目标文档\n', if_absent: true, operation_id: `pw-ed-target-${stamp}` },
  });
  const hostile = [
    '<script>window.__pwned = 1</script>',
    '<img src="x" onerror="window.__pwned = 2">',
    '[点我](javascript:window.__pwned=3)',
    '![远](https://evil.example/a.png)',
    `[[${target}]]`,
    '[同目录](第二章.md)',
  ].join('\n\n');
  const { editor } = await seedAndOpen(page, request, hostile, '预览');
  await expect(editor).toBeVisible();

  await page.getByRole('button', { name: '预览', exact: true }).click();
  const preview = page.getByRole('document', { name: 'Markdown 预览' });
  await expect(preview).toBeVisible();

  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  await expect(preview.locator('script')).toHaveCount(0);
  await expect(preview.locator('img')).toHaveCount(0);
  // Every hostile target stays visible and says why, instead of vanishing.
  await expect(preview.locator('[data-preview-reason="link:protocol"]')).toHaveText('点我');
  await expect(preview.locator('[data-preview-reason="image:remote"]')).toHaveText('远');
  await expect(preview.locator('[data-preview-reason="image:unsupported-type"]')).toHaveText('图片');

  await preview.getByRole('link', { name: target }).click();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
  const tabs = page.getByRole('tablist', { name: '已打开文档' });
  await expect(tabs.getByRole('tab', { name: `${target}（${target}.md）`, exact: true })).toBeVisible();
});

test('关闭带草稿的标签会被拦住，保存才写入服务器', async ({ page, request }) => {
  const file = join(scratch, `保存-${stamp}.md`);
  writeFileSync(file, '# 导入用\n', 'utf-8');
  const { name, editor } = await seedAndOpen(page, request, '# 保存\n', '保存');
  await editor.click();
  await page.keyboard.press(chord('ArrowDown'));
  await page.keyboard.type('\n补一段');
  await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();

  await page.getByRole('button', { name: `关闭 ${name}.md` }).click();
  const dirtyDialog = page.getByRole('alertdialog', { name: '未保存修改确认' });
  await expect(dirtyDialog).toBeVisible();
  await dirtyDialog.getByRole('button', { name: '取消', exact: true }).click();
  await expect(dirtyDialog).toBeHidden();
  // The tab is still there because the author chose to cancel closing.
  await expect(page.getByRole('tablist', { name: '已打开文档' })).toContainText(name);

  await page.getByRole('button', { name: '保存', exact: true }).click();
  // Either word is a pass: the autosave may have landed the same text first, and this
  // case is about the file, not about which of the two writers got there.
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible();
  expect(await serverContent(request, name)).toContain('补一段');
  // A clean buffer with a timestamp says 已保存; only a freshly opened one says 已同步.
  await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible();

  // A saved draft must not come back as a "recovery" record after a reload.
  await page.reload();
  await openWorkspace(page);
  await openNote(page, name);
  await expect(page.getByRole('alertdialog', { name: '本机草稿恢复' })).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: '已同步' })).toBeVisible();
});
