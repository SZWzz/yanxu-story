# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: ui-optimization.spec.ts >> 390px 已注册章节的所有工具栏动作均可点击，正文仍保留阅读宽度
- Location: browser-tests/ui-optimization.spec.ts:42:1

# Error details

```
Error: expect(received).toBeGreaterThan(expected)

Expected: > 240
Received:   216.375
```

# Test source

```ts
  1   | import { expect, test, type Page } from '@playwright/test';
  2   | import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';
  3   | 
  4   | let backend: IsolatedBackend;
  5   | let chapters: Array<{ id: string; title: string; note_path: string }>;
  6   | test.use({ viewport: { width: 1440, height: 1000 }, actionTimeout: 6000 });
  7   | test.beforeAll(async () => {
  8   |   backend = await startIsolatedBackend(4788, { AGENT_PLANS_ENABLED: '1' });
  9   |   chapters = [];
  10  |   for (const title of ['第一章 雨夜', '第二章 旧港', '第三章 夜航', '第七章 雾散', '第十章 来信']) {
  11  |     const r = await backend.api.post('/api/story/chapters?project_id=default', { data: {
  12  |       title, note_path: `${title}.md`, status: 'planned', content: `# ${title}\n\n${'灯塔的光掠过湿润的石阶。\n\n'.repeat(20)}`,
  13  |     } });
  14  |     expect(r.status()).toBe(200); chapters.push(await r.json());
  15  |   }
  16  |   const entities = [];
  17  |   for (const name of ['丙示例', '林渡']) {
  18  |     const r = await backend.api.post('/api/story/entities?project_id=default', { data: { kind: 'character', name, summary: '临时 UI 优化验收资料' } });
  19  |     expect(r.status()).toBe(200); entities.push(await r.json());
  20  |   }
  21  |   const relation = await backend.api.post('/api/story/relationships?project_id=default', { data: {
  22  |     source_entity_id: entities[0].id, target_entity_id: entities[1].id, relation_type: 'friend',
  23  |   } });
  24  |   expect(relation.status()).toBe(200);
  25  |   expect((await backend.api.post('/api/agent/sessions?project_id=default', { data: { title: 'UI 优化验收' } })).status()).toBe(200);
  26  | });
  27  | test.afterAll(async () => { await backend?.stop(); });
  28  | async function open(page: Page) {
  29  |   await page.goto(backend.origin);
  30  |   await expect(page.getByTestId('workspace-status')).toBeVisible();
  31  | }
  32  | async function settingsGroup(page: Page, label: string) {
  33  |   const nav = page.getByRole('navigation', { name: '设置分组' });
  34  |   if (await nav.isVisible()) await nav.getByRole('button', { name: label, exact: true }).click();
  35  |   else {
  36  |     await page.getByRole('button', { name: /设置分组/ }).click();
  37  |     await page.getByRole('option', { name: label, exact: true }).click();
  38  |     await page.getByRole('listbox').waitFor({ state: 'hidden' });
  39  |   }
  40  | }
  41  | 
  42  | test('390px 已注册章节的所有工具栏动作均可点击，正文仍保留阅读宽度', async ({ page }) => {
  43  |   await open(page); await page.getByRole('button', { name: '文稿', exact: true }).click();
  44  |   await page.locator(`[role=treeitem][data-path="${chapters[0].note_path}"]`).click();
  45  |   await expect(page.locator('.cm-content')).toBeVisible();
  46  |   await page.setViewportSize({ width: 390, height: 844 });
  47  |   const more = page.getByRole('button', { name: '文稿更多选项', exact: true });
  48  |   if (await more.isVisible()) await more.click();
  49  |   for (const name of ['打开本章蓝图', '讨论本章', '收起文稿工作区']) {
  50  |     const button = page.getByRole('button', { name, exact: true });
  51  |     await expect(button).toBeVisible();
  52  |     await expect.poll(async () => button.evaluate((e) => {
  53  |       const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  54  |       return r.x >= 0 && r.right <= innerWidth && !!hit && e.contains(hit);
  55  |     })).toBe(true);
  56  |   }
> 57  |   expect((await page.locator('.cm-content').boundingBox())!.width).toBeGreaterThan(240);
      |                                                                    ^ Error: expect(received).toBeGreaterThan(expected)
  58  | });
  59  | 
  60  | test('390px 交付问题章节有可读宽度，操作完整落在容器内', async ({ page }) => {
  61  |   await open(page); await page.setViewportSize({ width: 390, height: 844 });
  62  |   await page.getByRole('button', { name: '交付', exact: true }).click();
  63  |   const row = page.getByTestId('delivery-issues').locator('li').first();
  64  |   await expect(row).toBeVisible();
  65  |   await expect.poll(async () => row.locator('span').first().evaluate((e) => e.getBoundingClientRect().width)).toBeGreaterThan(180);
  66  |   for (const button of await row.getByRole('button').all()) {
  67  |     const r = await button.boundingBox(); expect(r!.x + r!.width).toBeLessThanOrEqual(390);
  68  |   }
  69  | });
  70  | 
  71  | test('390px 路由模式四项都在控件边界内，切分组保留项目草稿', async ({ page }) => {
  72  |   await open(page); await page.setViewportSize({ width: 390, height: 844 });
  73  |   await page.getByRole('button', { name: '设置', exact: true }).click();
  74  |   await settingsGroup(page, '项目');
  75  |   await page.getByLabel('项目名字', { exact: true }).fill('未保存书名');
  76  |   await settingsGroup(page, 'Agent 行为');
  77  |   const group = page.getByRole('tablist', { name: '工具路由模式' });
  78  |   await expect(group).toBeVisible();
  79  |   const rect = await group.boundingBox();
  80  |   for (const tab of await group.getByRole('tab').all()) {
  81  |     const r = await tab.boundingBox(); expect(r!.x).toBeGreaterThanOrEqual(rect!.x);
  82  |     expect(r!.x + r!.width).toBeLessThanOrEqual(rect!.x + rect!.width + 1);
  83  |   }
  84  |   await settingsGroup(page, '项目');
  85  |   await expect(page.getByLabel('项目名字', { exact: true })).toHaveValue('未保存书名');
  86  | });
  87  | 
  88  | test('图谱普通关系边可辨认，缩小容器后仍能看到选中节点', async ({ page }) => {
  89  |   await open(page); await page.getByRole('button', { name: '图谱', exact: true }).click();
  90  |   const node = page.getByRole('region', { name: '图谱工作面' }).getByRole('button', { name: '丙示例', exact: true });
  91  |   await expect(node).toBeVisible();
  92  |   const ratio = await page.locator('.react-flow__edge-path').first().evaluate((e) => {
  93  |     // CSS can return oklch as well as rgb. Let Chromium resolve both to sRGB pixels.
  94  |     const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
  95  |     const context = canvas.getContext('2d')!;
  96  |     const colors = [getComputedStyle(e).stroke, getComputedStyle(document.querySelector('[data-testid=graph-canvas]')!).backgroundColor];
  97  |     const light = colors.map((color) => {
  98  |       context.clearRect(0, 0, 1, 1); context.fillStyle = color; context.fillRect(0, 0, 1, 1);
  99  |       const rgb = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3);
  100 |       const v = rgb.map((c) => c / 255).map((c) => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
  101 |       return v[0] * .2126 + v[1] * .7152 + v[2] * .0722;
  102 |     });
  103 |     return (Math.max(...light) + .05) / (Math.min(...light) + .05);
  104 |   });
  105 |   expect(ratio).toBeGreaterThanOrEqual(3);
  106 | });
  107 | 
  108 | test('尺寸变化后图谱选中节点仍在画布内', async ({ page }) => {
  109 |   await open(page); await page.getByRole('button', { name: '图谱', exact: true }).click();
  110 |   const node = page.getByRole('region', { name: '图谱工作面' }).getByRole('button', { name: '丙示例', exact: true });
  111 |   await expect(node).toBeVisible();
  112 |   await node.click(); await page.setViewportSize({ width: 390, height: 844 });
  113 |   await expect.poll(async () => node.evaluate((e) => {
  114 |     const r = e.getBoundingClientRect(), c = document.querySelector('[data-testid=graph-canvas]')!.getBoundingClientRect();
  115 |     return r.left >= c.left && r.right <= c.right && r.top >= c.top && r.bottom <= c.bottom;
  116 |   })).toBe(true);
  117 | });
  118 | 
  119 | test('已有普通会话的项目可从 UI 启用计划并审阅具体步骤', async ({ page }) => {
  120 |   await open(page); await page.getByRole('button', { name: /^UI 优化验收/ }).click();
  121 |   const panel = page.getByTestId('plan-panel');
  122 |   await expect(panel).toHaveCount(0);
  123 |   await page.getByRole('textbox', { name: '创作要求' }).fill('/plan');
  124 |   await page.getByRole('option').filter({ hasText: '拟定执行计划' }).click();
  125 |   await panel.getByRole('button', { name: '启用执行计划', exact: true }).click();
  126 |   const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  127 |   await dialog.getByLabel('计划标题').fill('只读资料'); await dialog.getByLabel('计划目标').fill('整理待审摘要');
  128 |   await dialog.getByLabel('第 1 步标题').fill('读取灯塔');
  129 |   await dialog.getByLabel('第 1 步说明').fill('仅阅读灯塔资料，不写入任何正文。');
  130 |   await dialog.getByRole('button', { name: '提交候选', exact: true }).click();
  131 |   await page.getByText('步骤说明与验收', { exact: true }).click();
  132 |   await expect(page.getByText('仅阅读灯塔资料，不写入任何正文。', { exact: true })).toBeVisible();
  133 | });
  134 | 
  135 | test('/plan 从首页进入时只建会话并打开表单，取消后没有计划或模型回合', async ({ page }) => {
  136 |   await open(page);
  137 |   await expect(page.getByTestId('plan-panel')).toHaveCount(0);
  138 |   const before = (await (await backend.api.get('/api/agent/sessions?project_id=default')).json()).sessions;
  139 |   await page.getByRole('textbox', { name: '创作要求' }).fill('/plan');
  140 |   await page.getByRole('option').filter({ hasText: '拟定执行计划' }).click();
  141 |   const dialog = page.getByRole('dialog', { name: '拟定执行计划' });
  142 |   await expect(dialog).toBeVisible();
  143 |   await dialog.getByRole('button', { name: '取消', exact: true }).click();
  144 |   await expect(page.getByTestId('plan-panel')).toHaveCount(0);
  145 |   const after = (await (await backend.api.get('/api/agent/sessions?project_id=default')).json()).sessions;
  146 |   const created = after.filter((s: {id:string}) => !before.some((old: {id:string}) => old.id === s.id));
  147 |   expect(created).toHaveLength(1);
  148 |   const timeline = await (await backend.api.get(`/api/agent/sessions/${created[0].id}?project_id=default`)).json();
  149 |   expect(timeline.turns).toEqual([]);
  150 |   expect(await (await backend.api.get(`/api/projects/default/agent/plans?session_id=${created[0].id}`)).json()).toMatchObject({ plans: [] });
  151 | });
  152 | 
  153 | test('纯手工章节可明确确认完成后生成交付文件，刷新仍保留', async ({ page }) => {
  154 |   await open(page); await page.getByRole('button', { name: '交付', exact: true }).click();
  155 |   for (let i = 0; i < chapters.length; i += 1) {
  156 |     await page.getByTestId('delivery-issues').getByRole('button', { name: '确认本章完成', exact: true }).first().click();
  157 |     const dialog = page.getByRole('alertdialog', { name: '确认章节完成' });
```