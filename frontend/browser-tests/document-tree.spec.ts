import { expect, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T10: the document workspace against the real backend.
 *
 * Nothing is mocked. Each action has to produce a server-side change that is then read
 * back through the API, which is the only way to catch the failure this task exists to
 * prevent: a tree that looks right while the calls behind it are wrong, or a
 * confirmation dialog that counts its own numbers.
 *
 * Tree rows carry the file *name*, not the path, so the locators below match names
 * without `.md` while the API checks use full paths. `stamp` is taken per test because
 * one vault and one project serve the whole file: sharing a name made the second case's
 * create answer 409 and the third's folder hold the second's leftovers.
 */

const scratch = mkdtempSync(join(tmpdir(), 'storyide-import-'));

let project = '';
let stamp = '';

test.beforeEach(async ({ request }, testInfo) => {
  // 首次运行会先弹初始化弹窗挡住侧栏；以前这条文件靠字母序里更早的 spec 顺手建好作品，
  // 单独跑就红（2026-11-23 补上自己的前置）。
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  // `title` is what TestInfo actually carries; the case titles here are distinct.
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
});

async function openWorkspace(page: import('@playwright/test').Page) {
  await page.goto('/');
  await page.getByRole('complementary', { name: '全局导航' }).getByRole('button', { name: '文稿', exact: true }).click();
  await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
}

async function seedNote(request: import('@playwright/test').APIRequestContext, name: string) {
  const created = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`, {
    data: { content: `# ${name}\n`, if_absent: true, operation_id: `pw-seed-${name}` },
  });
  expect(created.status()).toBe(200);
}

/**
 * The folder is named by the server (`新文件夹`, then `新文件夹 2` when one exists), so
 * the new row is found by diffing `data-path` rather than by a name regex or a DOM
 * position: two default-named folders in one run made both of those ambiguous. The
 * diff is narrowed to the created prefix on purpose — unrelated rows can appear while a
 * test runs (the plugins directory is one, and it is still an open question for the
 * author), and a folder helper must not latch onto those.
 */
async function newFolder(page: import('@playwright/test').Page): Promise<string> {
  const paths = () =>
    page.locator('[role="treeitem"]').evaluateAll((rows) =>
      rows.map((row) => row.getAttribute('data-path') ?? ''),
    );
  const before = await paths();
  // Figma 016：新建文稿 / 新建目录 / 导入文件… 都收在工具栏的「＋」菜单里。
  await page.getByRole('button', { name: '新建文稿或目录' }).click();
  await page.getByRole('menuitem', { name: '新建目录' }).click();
  let created = '';
  await expect(async () => {
    const now = await paths();
    created = now.find((path) => !before.includes(path) && path.startsWith('新文件夹')) ?? '';
    expect(created).not.toBe('');
  }).toPass();
  return created;
}

/** The one tree row whose path is exactly this, no prefix or substring matching. */
function folderRow(page: import('@playwright/test').Page, path: string) {
  return page.locator(`[role="treeitem"][data-path="${path}"]`);
}

async function imported(page: import('@playwright/test').Page, name: string) {
  const file = join(scratch, `${name}.md`);
  writeFileSync(file, `# ${name}\n正文\n`, 'utf-8');
  await page.getByLabel('导入 Markdown 文件').setInputFiles(file);
  await expect(page.getByRole('list', { name: '导入结果' })).toContainText('已导入');
  const row = page.getByRole('treeitem', { name: new RegExp(name) });
  await expect(row).toBeVisible();
  return row;
}

async function listedPaths(request: import('@playwright/test').APIRequestContext) {
  const documents = await (await request.get(`/api/documents?project_id=${project}`)).json();
  return documents.documents.map((item: { path: string }) => item.path) as string[];
}

test('a file the backend knows about appears in the tree', async ({ page, request }) => {
  await seedNote(request, `种子-${stamp}`);
  await openWorkspace(page);
  await expect(page.getByRole('treeitem', { name: /种子/ })).toBeVisible();
});

test('creating a folder, importing a file and opening it all reach the server', async ({ page, request }) => {
  await openWorkspace(page);

  const folderPath = await newFolder(page);
  expect(folderPath).toMatch(/^新文件夹/);
  const listing = await (await request.get(`/api/notes?project_id=${project}`)).json();
  // The folder exists on disk only because POST /api/folders answered.
  expect(listing.folders).toContain(folderPath);

  const row = await imported(page, `导入-${stamp}`);
  expect(await listedPaths(request)).toContain(`导入-${stamp}.md`);

  await row.click();
  // T11 replaced the textarea with CodeMirror: the draft is text content now.
  await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(new RegExp(`导入-${stamp}`));
  await expect(page.getByRole('tablist', { name: '已打开文档' }).getByRole('tab', { name: `导入-${stamp}（导入-${stamp}.md）`, exact: true })).toBeVisible();

  // Move it into the folder through the same call the menu's item makes, then prove the
  // tree reads the new path back instead of keeping the row it had.
  const moved = await request.post(`/api/notes/move?project_id=${project}`, {
    data: {
      oldPath: `导入-${stamp}.md`,
      newPath: `${folderPath}/导入-${stamp}.md`,
      operation_id: `pw-move-${stamp}`,
    },
  });
  expect(moved.status()).toBe(200);

  await page.reload();
  await openWorkspace(page);
  await folderRow(page, folderPath).click();
  await expect(page.getByRole('treeitem', { name: new RegExp(`导入-${stamp}`) })).toHaveAttribute(
    'data-path',
    `${folderPath}/导入-${stamp}.md`,
  );
});

test('renaming from the keyboard moves the file on the server and keeps the extension', async ({
  page,
  request,
}) => {
  await seedNote(request, `改名前-${stamp}`);
  await openWorkspace(page);

  const row = page.getByRole('treeitem', { name: /改名前/ });
  await expect(row).toBeVisible();
  await row.focus();
  await row.press('F2');
  await page.getByLabel('新的名称').fill('改名后');
  await page.getByLabel('新的名称').press('Enter');

  await expect(page.getByRole('treeitem', { name: /改名后/ })).toBeVisible();
  const paths = await listedPaths(request);
  // The author typed no `.md`, and the file must still be a markdown document.
  expect(paths).toContain('改名后.md');
  expect(paths).not.toContain(`改名前-${stamp}.md`);
});

test('a non-empty folder asks for confirmation with the backend’s numbers, then restores', async ({
  page,
  request,
}) => {
  await seedNote(request, `回收-${stamp}`);
  await openWorkspace(page);
  const folderPath = await newFolder(page);

  const moved = await request.post(`/api/notes/move?project_id=${project}`, {
    data: {
      oldPath: `回收-${stamp}.md`,
      newPath: `${folderPath}/回收-${stamp}.md`,
      operation_id: `pw-into-${stamp}`,
    },
  });
  expect(moved.status()).toBe(200);

  await page.reload();
  await openWorkspace(page);
  const folder = folderRow(page, folderPath);
  await expect(folder).toBeVisible();
  const refused = page.waitForResponse(
    (response) => response.url().includes('/documents/trash') && response.status() === 409,
  );
  await folder.focus();
  await folder.press('Delete');

  const dialog = page.getByRole('alertdialog', { name: '移入回收区？' });
  await expect(dialog).toBeVisible();
  // The claim under test is that the dialog shows the *backend's* numbers, so the
  // expectation is read from the same 409 the browser got rather than hard-coded:
  // cases share one vault, so the absolute counts are whatever they are.
  const refusal = await refused;
  const impact = (await refusal.json()).detail.impact;
  expect(impact.documents).toBeGreaterThan(0);
  await expect(dialog).toContainText(`${impact.documents} 份文档`);
  await expect(dialog).toContainText(`${impact.chapters} 个章节条目`);
  await expect(dialog).toContainText(`${impact.entries} 个项目`);

  await dialog.getByRole('button', { name: '取消' }).click();
  await expect(folder).toBeVisible();

  await folder.focus();
  await folder.press('Delete');
  await dialog.getByRole('button', { name: '确认移入回收区' }).click();
  await expect(folder).toBeHidden();
  await expect(dialog).toBeHidden();

  const afterDelete = await (await request.get(`/api/notes?project_id=${project}`)).json();
  expect(afterDelete.folders).not.toContain(folderPath);
  expect(afterDelete.notes.map((item: { path: string }) => item.path)).not.toContain(
    `${folderPath}/回收-${stamp}.md`,
  );

  const panel = page.getByRole('button', { name: /^回收区/ });
  await expect(panel).toBeVisible();
  await panel.click();
  const trashFolderRow = page.getByTitle(folderPath, { exact: true }).locator('xpath=..');
  await expect(trashFolderRow).toHaveCount(1);
  await trashFolderRow.getByRole('button', { name: '恢复', exact: true }).click();

  await expect(folder).toBeVisible();
  const restored = await (await request.get(`/api/notes?project_id=${project}`)).json();
  expect(restored.folders).toContain(folderPath);
  expect(restored.notes.map((item: { path: string }) => item.path)).toContain(
    `${folderPath}/回收-${stamp}.md`,
  );
});

test('the document tree uses the Figma search row and separates export', async ({ page }) => {
  await openWorkspace(page);
  // Search, create and refresh share the 32px first row. Export sits below it as in
  // the Figma tree; none of their labels should become a tall, vertically wrapped rail.
  const search = await page.locator('#tree-search').locator('xpath=..').boundingBox();
  expect(search).not.toBeNull();
  const firstRow = [
    search!,
    await page.getByRole('button', { name: '新建文稿或目录' }).boundingBox(),
    await page.getByRole('button', { name: '刷新', exact: true }).boundingBox(),
  ];
  for (const box of firstRow) {
    expect(box).not.toBeNull();
    expect(box!.height).toBeLessThanOrEqual(32);
    expect(Math.abs(box!.y - search!.y)).toBeLessThanOrEqual(1);
  }
  const exportBox = await page.getByRole('button', { name: '导出全部' }).boundingBox();
  expect(exportBox).not.toBeNull();
  expect(exportBox!.height).toBeLessThanOrEqual(28);
  expect(exportBox!.y).toBeGreaterThan(search!.y + search!.height);

  for (const label of ['新建文稿或目录', '导出全部']) {
    const box = await page.getByRole('button', { name: label }).boundingBox();
    expect(box, label).not.toBeNull();
    expect(box!.height, label).toBeLessThanOrEqual(32);
  }
  await page.getByRole('button', { name: '新建文稿或目录' }).click();
  for (const label of ['新建文稿', '新建目录', '导入文件…']) {
    const box = await page.getByRole('menuitem', { name: label }).boundingBox();
    expect(box, label).not.toBeNull();
    expect(box!.height, label).toBeLessThanOrEqual(30);
  }
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '新建文稿或目录' }).click();
});

test('the search box asks the server for content matches and can open one', async ({ page, request }) => {
  const needle = `水声-${stamp}`;
  const created = await request.post(`/api/notes/${encodeURIComponent(`伏笔-${stamp}.md`)}?project_id=${project}`, {
    data: {
      content: `# 伏笔\n${needle} 在河面上\n`,
      if_absent: true,
      operation_id: `pw-search-${stamp}`,
    },
  });
  expect(created.status()).toBe(200);

  await openWorkspace(page);
  // The name filter cannot find it: the text is inside the file, not in its name.
  const box = page.getByRole('searchbox', { name: '按名称查找文件' });
  await box.fill(needle);
  await expect(page.getByRole('treeitem')).toHaveCount(0);

  await box.press('Enter');
  const hit = page.getByRole('button', { name: new RegExp(`伏笔-${stamp}\\.md`) });
  await expect(hit).toBeVisible();
  // The server marks the match with <mark>; the workspace must show it as text.
  await expect(page.getByLabel('全文匹配').locator('mark')).toHaveCount(0);
  expect(await hit.textContent()).toContain(needle);

  await hit.click();
  await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(new RegExp(needle));
});

test('a leaf deletes without asking, and nothing in the flow errors', async ({ page, request }) => {
  const bad: string[] = [];
  page.on('response', (response) => {
    // A non-empty delete *expects* a 409: that answer is what the dialog renders.
    const expectedConflict = response.status() === 409 && response.url().includes('/documents/trash');
    if (response.status() >= 400 && !expectedConflict) bad.push(`${response.status()} ${response.url()}`);
  });
  const consoleErrors: string[] = [];
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });

  await seedNote(request, `单文件-${stamp}`);
  await openWorkspace(page);
  const row = page.getByRole('treeitem', { name: /单文件/ });
  await expect(row).toBeVisible();
  await row.press('Delete');

  // A single document has no children to warn about, so it goes straight to the trash.
  await expect(page.getByRole('treeitem', { name: /单文件/ })).toHaveCount(0);
  await expect(page.getByRole('alertdialog', { name: '移入回收区？' })).toHaveCount(0);
  const listing = await (await request.get(`/api/notes?project_id=${project}`)).json();
  expect(listing.notes.map((item: { path: string }) => item.path)).not.toContain(`单文件-${stamp}.md`);

  expect(bad).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test('新建文稿：建出来就进重命名态，命名之后服务端真有一份文稿（Figma 016）', async ({ page, request }) => {
  await openWorkspace(page);
  const name = `新建即命名-${stamp}`;

  await page.getByRole('button', { name: '新建文稿或目录' }).click();
  await page.getByRole('menuitem', { name: '新建文稿' }).click();

  // 建完立刻进重命名态：输入框里是临时名，作者不用去树里找那一条。
  const input = page.getByRole('textbox', { name: '新的名称' });
  await expect(input).toBeVisible();
  await expect(input).toHaveValue(/未命名文稿/);

  await input.fill(name);
  await input.press('Enter');

  // 服务端那一侧真有一份文稿，而且只有这一份叫这个名字。
  await expect(async () => {
    const listed = await (await request.get(`/api/notes?project_id=${project}`)).json();
    const matches = (listed.notes ?? []).filter((note: { path: string }) => note.path === `${name}.md`);
    expect(matches).toHaveLength(1);
  }).toPass({ timeout: 10_000 });
  await expect(page.getByRole('treeitem', { name: new RegExp(name) })).toBeVisible();
});

test('草稿树在宽窗口并排、窄窗口覆盖，收起目录把宽度还给正文', async ({ page }) => {
  // 2026-11-22 审计 P1-1：判据是**窗口**宽度，不是文稿栏自己多宽。
  // 旧规则下 1440 窗口的文稿栏（676px）被当成"窄"，树变成浮层压住正文首行 269px。
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: '打开文稿' }).click();
  await page.getByTestId('document-start-guide').getByRole('button', { name: '文稿', exact: true }).click();
  const tree = page.getByTestId('dock-tree');
  await expect(tree).toBeVisible();
  await expect(tree).toHaveCSS('position', 'static');
  await expect(tree).not.toHaveAttribute('role', 'dialog');
  await expect(page.getByTestId('dock-tree-scrim')).toHaveCount(0);

  // 并排时正文首行不被树压住：树的右边缘在正文左边缘左边。
  const treeBox = (await tree.boundingBox())!;
  const paperBox = (await page.getByTestId('manuscript-paper').boundingBox())!;
  expect(treeBox.x + treeBox.width).toBeLessThanOrEqual(paperBox.x + 1);

  const sideBySidePaper = paperBox.width;
  await page.getByRole('button', { name: '收起草稿树' }).click();
  await expect(tree).toHaveCount(0);
  expect((await page.getByTestId('manuscript-paper').boundingBox())!.width).toBeGreaterThan(sideBySidePaper);

  // 放大文稿后仍是并排（窗口没变窄）。
  await page.getByRole('button', { name: '展开草稿树' }).click();
  await page.getByRole('button', { name: '放大', exact: true }).click();
  await expect(tree).toBeVisible();
  await expect(tree).toHaveCSS('position', 'static');

  // 窗口真的窄下来才覆盖，并且带遮罩与对话框语义。
  await page.setViewportSize({ width: 900, height: 900 });
  await expect(tree).toHaveCSS('position', 'absolute');
  await expect(tree).toHaveAttribute('role', 'dialog');
  await expect(page.getByTestId('dock-tree-scrim')).toBeVisible();

  // 覆盖层有出口：Escape 收起。
  await page.keyboard.press('Escape');
  await expect(tree).toHaveCount(0);
});
