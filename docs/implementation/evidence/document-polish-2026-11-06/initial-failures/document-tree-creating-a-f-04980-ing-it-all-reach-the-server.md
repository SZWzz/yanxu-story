# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: document-tree.spec.ts >> creating a folder, importing a file and opening it all reach the server
- Location: browser-tests/document-tree.spec.ts:96:1

# Error details

```
Error: expect(locator).toContainText(expected) failed

Locator: getByRole('list', { name: '已打开文档' })
Expected substring: "导入-creatingafol.md"
Received string:    "导入-creatingafol×"
Timeout: 5000ms

Call log:
  - Expect "toContainText" getByRole('list', { name: '已打开文档' }) with timeout 5000ms
  - waiting for getByRole('list', { name: '已打开文档' })
    14 × locator resolved to <ul aria-label="已打开文档" class="flex min-h-8 shrink-0 flex-nowrap gap-1 overflow-x-auto">…</ul>
       - unexpected value "导入-creatingafol×"

```

```yaml
- list "已打开文档":
  - listitem:
    - button "导入-creatingafol.md" [pressed]: 导入-creatingafol
    - button "关闭 导入-creatingafol.md": ×
```

# Test source

```ts
  11  |  * prevent: a tree that looks right while the calls behind it are wrong, or a
  12  |  * confirmation dialog that counts its own numbers.
  13  |  *
  14  |  * Tree rows carry the file *name*, not the path, so the locators below match names
  15  |  * without `.md` while the API checks use full paths. `stamp` is taken per test because
  16  |  * one vault and one project serve the whole file: sharing a name made the second case's
  17  |  * create answer 409 and the third's folder hold the second's leftovers.
  18  |  */
  19  | 
  20  | const scratch = mkdtempSync(join(tmpdir(), 'storyide-import-'));
  21  | 
  22  | let project = '';
  23  | let stamp = '';
  24  | 
  25  | test.beforeEach(async ({ request }, testInfo) => {
  26  |   project = (await (await request.get('/api/config')).json()).story.projectId;
  27  |   // `title` is what TestInfo actually carries; the case titles here are distinct.
  28  |   stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
  29  | });
  30  | 
  31  | async function openWorkspace(page: import('@playwright/test').Page) {
  32  |   await page.goto('/');
  33  |   await page.getByRole('button', { name: '打开文稿' }).click();
  34  |   await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible();
  35  | }
  36  | 
  37  | async function seedNote(request: import('@playwright/test').APIRequestContext, name: string) {
  38  |   const created = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`, {
  39  |     data: { content: `# ${name}\n`, if_absent: true, operation_id: `pw-seed-${name}` },
  40  |   });
  41  |   expect(created.status()).toBe(200);
  42  | }
  43  | 
  44  | /**
  45  |  * The folder is named by the server (`新文件夹`, then `新文件夹 2` when one exists), so
  46  |  * the new row is found by diffing `data-path` rather than by a name regex or a DOM
  47  |  * position: two default-named folders in one run made both of those ambiguous. The
  48  |  * diff is narrowed to the created prefix on purpose — unrelated rows can appear while a
  49  |  * test runs (the plugins directory is one, and it is still an open question for the
  50  |  * author), and a folder helper must not latch onto those.
  51  |  */
  52  | async function newFolder(page: import('@playwright/test').Page): Promise<string> {
  53  |   const paths = () =>
  54  |     page.locator('[role="treeitem"]').evaluateAll((rows) =>
  55  |       rows.map((row) => row.getAttribute('data-path') ?? ''),
  56  |     );
  57  |   const before = await paths();
  58  |   // Figma 016：新建文稿 / 新建目录 / 导入文件… 都收在工具栏的「＋」菜单里。
  59  |   await page.getByRole('button', { name: '新建文稿或目录' }).click();
  60  |   await page.getByRole('menuitem', { name: '新建目录' }).click();
  61  |   let created = '';
  62  |   await expect(async () => {
  63  |     const now = await paths();
  64  |     created = now.find((path) => !before.includes(path) && path.startsWith('新文件夹')) ?? '';
  65  |     expect(created).not.toBe('');
  66  |   }).toPass();
  67  |   return created;
  68  | }
  69  | 
  70  | /** The one tree row whose path is exactly this, no prefix or substring matching. */
  71  | function folderRow(page: import('@playwright/test').Page, path: string) {
  72  |   return page.locator(`[role="treeitem"][data-path="${path}"]`);
  73  | }
  74  | 
  75  | async function imported(page: import('@playwright/test').Page, name: string) {
  76  |   const file = join(scratch, `${name}.md`);
  77  |   writeFileSync(file, `# ${name}\n正文\n`, 'utf-8');
  78  |   await page.getByLabel('导入 Markdown 文件').setInputFiles(file);
  79  |   await expect(page.getByRole('list', { name: '导入结果' })).toContainText('已导入');
  80  |   const row = page.getByRole('treeitem', { name: new RegExp(name) });
  81  |   await expect(row).toBeVisible();
  82  |   return row;
  83  | }
  84  | 
  85  | async function listedPaths(request: import('@playwright/test').APIRequestContext) {
  86  |   const documents = await (await request.get(`/api/documents?project_id=${project}`)).json();
  87  |   return documents.documents.map((item: { path: string }) => item.path) as string[];
  88  | }
  89  | 
  90  | test('a file the backend knows about appears in the tree', async ({ page, request }) => {
  91  |   await seedNote(request, `种子-${stamp}`);
  92  |   await openWorkspace(page);
  93  |   await expect(page.getByRole('treeitem', { name: /种子/ })).toBeVisible();
  94  | });
  95  | 
  96  | test('creating a folder, importing a file and opening it all reach the server', async ({ page, request }) => {
  97  |   await openWorkspace(page);
  98  | 
  99  |   const folderPath = await newFolder(page);
  100 |   expect(folderPath).toMatch(/^新文件夹/);
  101 |   const listing = await (await request.get(`/api/notes?project_id=${project}`)).json();
  102 |   // The folder exists on disk only because POST /api/folders answered.
  103 |   expect(listing.folders).toContain(folderPath);
  104 | 
  105 |   const row = await imported(page, `导入-${stamp}`);
  106 |   expect(await listedPaths(request)).toContain(`导入-${stamp}.md`);
  107 | 
  108 |   await row.click();
  109 |   // T11 replaced the textarea with CodeMirror: the draft is text content now.
  110 |   await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(new RegExp(`导入-${stamp}`));
> 111 |   await expect(page.getByRole('list', { name: '已打开文档' })).toContainText(`导入-${stamp}.md`);
      |                                                           ^ Error: expect(locator).toContainText(expected) failed
  112 | 
  113 |   // Move it into the folder through the same call the menu's item makes, then prove the
  114 |   // tree reads the new path back instead of keeping the row it had.
  115 |   const moved = await request.post(`/api/notes/move?project_id=${project}`, {
  116 |     data: {
  117 |       oldPath: `导入-${stamp}.md`,
  118 |       newPath: `${folderPath}/导入-${stamp}.md`,
  119 |       operation_id: `pw-move-${stamp}`,
  120 |     },
  121 |   });
  122 |   expect(moved.status()).toBe(200);
  123 | 
  124 |   await page.reload();
  125 |   await openWorkspace(page);
  126 |   await folderRow(page, folderPath).click();
  127 |   await expect(page.getByRole('treeitem', { name: new RegExp(`导入-${stamp}`) })).toHaveAttribute(
  128 |     'data-path',
  129 |     `${folderPath}/导入-${stamp}.md`,
  130 |   );
  131 | });
  132 | 
  133 | test('renaming from the keyboard moves the file on the server and keeps the extension', async ({
  134 |   page,
  135 |   request,
  136 | }) => {
  137 |   await seedNote(request, `改名前-${stamp}`);
  138 |   await openWorkspace(page);
  139 | 
  140 |   const row = page.getByRole('treeitem', { name: /改名前/ });
  141 |   await expect(row).toBeVisible();
  142 |   await row.focus();
  143 |   await row.press('F2');
  144 |   await page.getByLabel('新的名称').fill('改名后');
  145 |   await page.getByLabel('新的名称').press('Enter');
  146 | 
  147 |   await expect(page.getByRole('treeitem', { name: /改名后/ })).toBeVisible();
  148 |   const paths = await listedPaths(request);
  149 |   // The author typed no `.md`, and the file must still be a markdown document.
  150 |   expect(paths).toContain('改名后.md');
  151 |   expect(paths).not.toContain(`改名前-${stamp}.md`);
  152 | });
  153 | 
  154 | test('a non-empty folder asks for confirmation with the backend’s numbers, then restores', async ({
  155 |   page,
  156 |   request,
  157 | }) => {
  158 |   await seedNote(request, `回收-${stamp}`);
  159 |   await openWorkspace(page);
  160 |   const folderPath = await newFolder(page);
  161 | 
  162 |   const moved = await request.post(`/api/notes/move?project_id=${project}`, {
  163 |     data: {
  164 |       oldPath: `回收-${stamp}.md`,
  165 |       newPath: `${folderPath}/回收-${stamp}.md`,
  166 |       operation_id: `pw-into-${stamp}`,
  167 |     },
  168 |   });
  169 |   expect(moved.status()).toBe(200);
  170 | 
  171 |   await page.reload();
  172 |   await openWorkspace(page);
  173 |   const folder = folderRow(page, folderPath);
  174 |   await expect(folder).toBeVisible();
  175 |   const refused = page.waitForResponse(
  176 |     (response) => response.url().includes('/documents/trash') && response.status() === 409,
  177 |   );
  178 |   await folder.focus();
  179 |   await folder.press('Delete');
  180 | 
  181 |   const dialog = page.getByRole('alertdialog', { name: '移入回收区？' });
  182 |   await expect(dialog).toBeVisible();
  183 |   // The claim under test is that the dialog shows the *backend's* numbers, so the
  184 |   // expectation is read from the same 409 the browser got rather than hard-coded:
  185 |   // cases share one vault, so the absolute counts are whatever they are.
  186 |   const refusal = await refused;
  187 |   const impact = (await refusal.json()).detail.impact;
  188 |   expect(impact.documents).toBeGreaterThan(0);
  189 |   await expect(dialog).toContainText(`${impact.documents} 份文档`);
  190 |   await expect(dialog).toContainText(`${impact.chapters} 个章节条目`);
  191 |   await expect(dialog).toContainText(`${impact.entries} 个项目`);
  192 | 
  193 |   await dialog.getByRole('button', { name: '取消' }).click();
  194 |   await expect(folder).toBeVisible();
  195 | 
  196 |   await folder.focus();
  197 |   await folder.press('Delete');
  198 |   await dialog.getByRole('button', { name: '确认移入回收区' }).click();
  199 |   await expect(folder).toBeHidden();
  200 |   await expect(dialog).toBeHidden();
  201 | 
  202 |   const afterDelete = await (await request.get(`/api/notes?project_id=${project}`)).json();
  203 |   expect(afterDelete.folders).not.toContain(folderPath);
  204 |   expect(afterDelete.notes.map((item: { path: string }) => item.path)).not.toContain(
  205 |     `${folderPath}/回收-${stamp}.md`,
  206 |   );
  207 | 
  208 |   const panel = page.getByRole('button', { name: /^回收区/ });
  209 |   await expect(panel).toBeVisible();
  210 |   await panel.click();
  211 |   const trashFolderRow = page.getByTitle(folderPath, { exact: true }).locator('xpath=..');
```