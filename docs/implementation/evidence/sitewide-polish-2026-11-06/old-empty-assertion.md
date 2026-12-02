# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: story-material-layout.spec.ts >> 搜索与整行选中保持一致，技术信息默认收起且可查看
- Location: browser-tests/story-material-layout.spec.ts:98:1

# Error details

```
Error: expect(locator).toContainText(expected) failed

Locator: getByRole('tree', { name: '资料库列表' })
Expected substring: "这一面还没有条目"
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toContainText" getByRole('tree', { name: '资料库列表' }) with timeout 5000ms
  - waiting for getByRole('tree', { name: '资料库列表' })
    - locator resolved to <ul role="tree" tabindex="-1" aria-label="资料库列表" class="flex min-h-0 flex-1 flex-col gap-4 overflow-auto text-ui">…</ul>
    - unexpected value "读取中"

```

```yaml
- complementary "项目与创作任务":
  - button "切换项目"
  - button "展开任务侧栏"
  - button "新建对话"
  - button "首页"
  - navigation "项目内容":
    - button "文稿"
    - button "故事资料" [pressed]
    - button "图谱"
    - button "蓝图"
    - button "交付"
  - button "设置"
- region "当前任务对话":
  - text: 项目 default
  - region "故事资料":
    - heading "故事资料" [level=2]
    - button "切换资料面"
    - button "筛选"
    - button "管理"
    - button "重新读取"
    - button "新建资料"
    - search "查找故事资料":
      - text: 搜索设定
      - textbox "搜索设定":
        - /placeholder: 搜索名称、别名或简介
        - text: 没有匹配的灯塔资料
      - button "清空资料搜索": 清空
    - region "快速查阅":
      - button "最近查看" [pressed]
      - button "本章资料" [disabled]
      - button "清空最近查看": 清空
      - list:
        - listitem:
          - button "最近查看 灯塔资料视觉验证": 灯塔资料视觉验证
    - region "资料库空状态":
      - heading "没有找到匹配的资料" [level=2]
      - paragraph: 试试其他关键词，或清除筛选后查看资料。
      - button "清除资料筛选"
```

# Test source

```ts
  55  |   await expect(editor).toHaveText('写作中的正文仍在');
  56  | });
  57  | 
  58  | test('文稿并排时资料详情保留阅读宽度，返回列表后可继续查找', async ({ page, request }) => {
  59  |   await page.setViewportSize({ width: 1440, height: 1000 });
  60  |   const project = (await (await request.get('/api/config')).json()).story.projectId;
  61  |   const name = `并排阅读-${Date.now()}`;
  62  |   const created = await request.post(`/api/story/entities?project_id=${project}`, {
  63  |     data: { kind: 'character', name, summary: '守灯人记录每一次涨潮。'.repeat(40) },
  64  |   });
  65  |   expect(created.status()).toBe(200);
  66  |   await page.goto('/');
  67  |   await expect(page.getByTestId('workspace-status')).toBeVisible();
  68  |   await openStoryPanel(page);
  69  |   await page.getByRole('treeitem', { name, exact: true }).click();
  70  |   const detail = page.getByTestId('story-entity-detail');
  71  |   await detail.getByRole('button', { name: '更多', exact: true }).click();
  72  |   await detail.getByRole('menuitem', { name: /打开 .*\.md/ }).click();
  73  |   await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  74  |   await expect(page.getByTestId('story-entity-list-pane')).not.toBeVisible();
  75  |   const box = await detail.boundingBox();
  76  |   expect(box!.width).toBeGreaterThanOrEqual(360);
  77  |   await expect(detail.getByRole('heading', { name, exact: true })).toBeVisible();
  78  |   const summary = await detail.getByTestId('entity-summary').boundingBox();
  79  |   expect(summary!.height).toBeLessThanOrEqual(90);
  80  |   expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);
  81  |   await page.getByRole('button', { name: '返回资料库', exact: true }).click();
  82  |   await expect(page.getByTestId('story-entity-list-pane')).toBeVisible();
  83  |   await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
  84  | });
  85  | 
  86  | test('新建资料按钮的浅深色文字均可读', async ({ page }) => {
  87  |   for (const theme of ['light', 'dark']) {
  88  |     await page.goto('/');
  89  |     await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
  90  |     await page.reload();
  91  |     await expect(page.getByTestId('workspace-status')).toBeVisible();
  92  |     await openStoryPanel(page);
  93  |     const contrast = await measureContrast(page.getByRole('button', { name: '新建资料', exact: true }));
  94  |     expect(contrast.ratio, `${theme} 新建资料`).toBeGreaterThanOrEqual(4.5);
  95  |   }
  96  | });
  97  | 
  98  | test('搜索与整行选中保持一致，技术信息默认收起且可查看', async ({ page, request }, testInfo) => {
  99  |   await page.setViewportSize({ width: 1440, height: 900 });
  100 |   const project = (await (await request.get('/api/config')).json()).story.projectId;
  101 |   const name = '灯塔资料视觉验证';
  102 |   const created = await request.post(`/api/story/entities?project_id=${project}`, {
  103 |     data: { kind: 'character', name, summary: '守灯人记录每一次涨潮。' },
  104 |   });
  105 |   expect(created.status()).toBe(200);
  106 |   const entity = await created.json();
  107 |   await page.goto('/');
  108 |   await expect(page.getByTestId('workspace-status')).toBeVisible();
  109 |   await openStoryPanel(page);
  110 |   await expect(page.getByTestId('story-entity-tally')).toHaveCount(0);
  111 |   const createStyle = await page.getByRole('button', { name: '新建资料', exact: true }).evaluate((button) => ({
  112 |     height: getComputedStyle(button).height, radius: getComputedStyle(button).borderRadius,
  113 |   }));
  114 |   expect(createStyle).toEqual({ height: '32px', radius: '8px' });
  115 |   const search = page.getByRole('textbox', { name: '搜索设定' });
  116 |   await expect(search).toBeVisible();
  117 |   await search.fill(name);
  118 |   await search.press('Enter');
  119 |   await expect(search).toBeVisible();
  120 |   await expect(search).toHaveValue(name);
  121 |   const treeitem = page.getByRole('treeitem', { name, exact: true });
  122 |   await treeitem.click();
  123 |   const row = page.locator(`[data-material-id="${entity.id}"]`);
  124 |   const more = row.getByRole('button', { name: `${name}（人物）的更多操作` });
  125 |   const geometry = await row.evaluate((item) => {
  126 |     const button = item.querySelector('button[aria-haspopup="menu"]')!;
  127 |     const r = item.getBoundingClientRect();
  128 |     const b = button.getBoundingClientRect();
  129 |     return { height: r.height, right: r.right, buttonRight: b.right, background: getComputedStyle(item).backgroundColor };
  130 |   });
  131 |   expect(geometry.height).toBeGreaterThanOrEqual(52);
  132 |   expect(geometry.background).not.toBe('rgba(0, 0, 0, 0)');
  133 |   expect(geometry.buttonRight).toBeLessThanOrEqual(geometry.right);
  134 |   const info = page.getByTestId('story-entity-detail').locator('details').filter({ hasText: '资料信息' });
  135 |   await expect(info).not.toHaveAttribute('open', '');
  136 |   await info.locator('summary').click();
  137 |   const meta = page.getByTestId('entity-header-meta');
  138 |   await expect(meta).toContainText(entity.revision_id.slice(0, 12));
  139 |   await expect(meta.locator('[title]')).toHaveAttribute('title', entity.revision_id);
  140 |   await expect(meta).toContainText('0 条关联');
  141 |   await expect(meta).toContainText('0 条证据');
  142 |   await more.click();
  143 |   await page.getByRole('menu').press('Escape');
  144 |   await expect(more).toBeFocused();
  145 |   await expect(page.getByRole('menu')).not.toBeVisible();
  146 |   await page.screenshot({ path: testInfo.outputPath('materials-desktop.png') });
  147 | 
  148 |   await page.setViewportSize({ width: 390, height: 844 });
  149 |   await expect(page.getByTestId('story-entity-detail')).toBeVisible();
  150 |   expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  151 |   await page.getByRole('button', { name: '返回资料库' }).click();
  152 |   await expect(search).toBeVisible();
  153 |   await search.fill('没有匹配的灯塔资料');
  154 |   await search.press('Enter');
> 155 |   await expect(page.getByRole('tree', { name: '资料库列表' })).toContainText('这一面还没有条目');
      |                                                           ^ Error: expect(locator).toContainText(expected) failed
  156 |   await search.fill(name);
  157 |   await search.press('Enter');
  158 |   await treeitem.click();
  159 |   await expect(page.getByTestId('entity-header-meta')).toContainText('0 条关联');
  160 |   await expect(page.getByTestId('entity-header-meta')).toContainText('0 条证据');
  161 |   await expect(page.getByText('读取图片槽…', { exact: true })).not.toBeVisible();
  162 |   await page.getByRole('button', { name: '故事关联', exact: true }).click();
  163 |   const chapters = page.getByTestId('entity-relations-summary').getByText('0 处', { exact: true });
  164 |   await expect(chapters).toBeVisible();
  165 |   const chapterGeometry = await chapters.evaluate((value) => ({
  166 |     width: value.getBoundingClientRect().width, parentWidth: value.parentElement!.getBoundingClientRect().width,
  167 |   }));
  168 |   expect(chapterGeometry.width).toBeGreaterThan(chapterGeometry.parentWidth / 2);
  169 |   expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  170 |   await page.screenshot({ path: testInfo.outputPath('materials-mobile.png') });
  171 | });
  172 | 
  173 | test('设定采用段落阅读，人物性格优先且故事关联按需查看', async ({ page, request }, testInfo) => {
  174 |   await page.setViewportSize({ width: 1440, height: 900 });
  175 |   const project = (await (await request.get('/api/config')).json()).story.projectId;
  176 |   const name = '资料详情行式阅读验证';
  177 |   const created = await request.post(`/api/story/entities?project_id=${project}`, {
  178 |     data: { kind: 'character', name, summary: '守灯人的简短介绍' },
  179 |   });
  180 |   expect(created.status()).toBe(200);
  181 |   const row = await created.json();
  182 |   const profile = await request.patch(`/api/story/entities/${row.id}/profile?project_id=${project}`, {
  183 |     data: { expected_revision_id: row.revision_id, profile: { gender: '女', appearance: '银发', personality: '克制', goals: '守住灯塔，等失踪的同伴归来。', background: '曾是港口的引水人。风暴之后留下守灯，不再出海。' } },
  184 |   });
  185 |   expect(profile.status()).toBe(200);
  186 |   await page.goto('/');
  187 |   await expect(page.getByTestId('workspace-status')).toBeVisible();
  188 |   await openStoryPanel(page);
  189 |   await page.getByRole('textbox', { name: '搜索设定' }).fill(name);
  190 |   await page.getByRole('textbox', { name: '搜索设定' }).press('Enter');
  191 |   await page.getByRole('treeitem', { name, exact: true }).click();
  192 |   const detail = page.getByTestId('story-entity-detail');
  193 |   const field = detail.getByTestId('profile-read-gender');
  194 |   await expect(field).toHaveText('女');
  195 |   const extensions = detail.getByRole('region', { name: '扩展属性', exact: true });
  196 |   await expect(extensions.getByRole('button', { name: '收起扩展属性' })).toHaveAttribute('aria-expanded', 'true');
  197 |   const profileBox = await detail.getByRole('region', { name: '人物设定', exact: true }).boundingBox();
  198 |   const extensionsBox = await extensions.boundingBox();
  199 |   expect(profileBox!.y).toBeGreaterThanOrEqual(extensionsBox!.y + extensionsBox!.height);
  200 |   const geometry = await field.evaluate((value) => {
  201 |     const label = value.closest('dd')!.previousElementSibling!;
  202 |     const a = label.getBoundingClientRect();
  203 |     const b = value.getBoundingClientRect();
  204 |     return { labelBottom: a.bottom, valueTop: b.top, dx: Math.abs(a.x - b.x) };
  205 |   });
  206 |   expect(geometry.valueTop).toBeGreaterThan(geometry.labelBottom);
  207 |   expect(geometry.dx).toBeLessThanOrEqual(2);
  208 |   await expect(detail.getByRole('button', { name: '设定', exact: true })).toHaveAttribute('aria-pressed', 'true');
  209 |   await expect(detail.getByTestId('entity-relations-summary')).not.toBeVisible();
  210 |   const personalityBox = await detail.getByTestId('profile-read-personality').boundingBox();
  211 |   const genderBox = await field.boundingBox();
  212 |   expect(personalityBox!.y).toBeLessThan(genderBox!.y);
  213 |   const titleBox = await detail.getByRole('heading', { name, exact: true }).boundingBox();
  214 |   const summaryBox = await detail.getByText('守灯人的简短介绍', { exact: true }).boundingBox();
  215 |   expect(summaryBox!.y - (titleBox!.y + titleBox!.height)).toBeLessThanOrEqual(12);
  216 |   await detail.getByRole('region', { name: '人物设定', exact: true }).getByRole('button', { name: '编辑', exact: true }).click();
  217 |   await expect(detail.getByRole('textbox', { name: '外貌', exact: true })).toHaveValue('银发');
  218 |   await detail.getByRole('textbox', { name: '外貌', exact: true }).fill('银发，常穿旧衣');
  219 |   await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  220 |   await expect(detail.getByTestId('entity-relations-summary')).toBeVisible();
  221 |   await detail.getByRole('button', { name: '设定', exact: true }).click();
  222 |   await expect(detail.getByRole('textbox', { name: '外貌', exact: true })).toHaveValue('银发，常穿旧衣');
  223 |   await detail.getByRole('button', { name: '取消编辑', exact: true }).click();
  224 |   await expect(field).toHaveText('女');
  225 |   for (const [theme, width, height] of [['light', 1440, 900], ['dark', 916, 1166], ['dark', 390, 844]] as const) {
  226 |     await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
  227 |     await page.setViewportSize({ width, height });
  228 |     await page.reload();
  229 |     await openStoryPanel(page);
  230 |     await page.getByRole('textbox', { name: '搜索设定' }).fill(name);
  231 |     await page.getByRole('textbox', { name: '搜索设定' }).press('Enter');
  232 |     await page.getByRole('treeitem', { name, exact: true }).click();
  233 |     await expect(detail.getByTestId('profile-read-personality')).toHaveText('克制');
  234 |     const bodyContrast = await measureContrast(detail.getByTestId('profile-read-personality'));
  235 |     const labelContrast = await measureContrast(detail.locator('dt').filter({ hasText: '性格' }));
  236 |     expect(bodyContrast.ratio, `${theme} 设定正文`).toBeGreaterThanOrEqual(4.5);
  237 |     expect(labelContrast.ratio, `${theme} 设定标签`).toBeGreaterThanOrEqual(4.5);
  238 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  239 |     await page.screenshot({ path: testInfo.outputPath(`profile-${theme}-${width}.png`) });
  240 |   }
  241 | });
  242 | 
  243 | test('390px 详情保留正文滚动区、编辑入口与返回列表', async ({ page, request }) => {
  244 |   await page.setViewportSize({ width: 390, height: 844 });
  245 |   const project = (await (await request.get('/api/config')).json()).story.projectId;
  246 |   const name = '窄屏资料排版验证';
  247 |   const created = await request.post(`/api/story/entities?project_id=${project}`, {
  248 |     data: { kind: 'character', name, summary: '长简介仍需保持正常阅读，不能被图像与操作按钮挤成单字竖排。'.repeat(20) },
  249 |   });
  250 |   expect(created.status()).toBe(200);
  251 |   await page.goto('/');
  252 |   await expect(page.getByTestId('workspace-status')).toBeVisible();
  253 |   await openStoryPanel(page);
  254 |   await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);
  255 |   await page.getByRole('treeitem', { name, exact: true }).click();
```