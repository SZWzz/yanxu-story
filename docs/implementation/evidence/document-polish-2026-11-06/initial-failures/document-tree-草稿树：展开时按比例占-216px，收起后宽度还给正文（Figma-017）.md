# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: document-tree.spec.ts >> 草稿树：展开时按比例占 216px，收起后宽度还给正文（Figma 017）
- Location: browser-tests/document-tree.spec.ts:339:1

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: 216
Received: 288
```

# Page snapshot

```yaml
- generic [ref=e3]:
  - complementary "项目与创作任务" [ref=e5]:
    - generic [ref=e6]:
      - button "切换项目" [ref=e7]:
        - generic [aria-hidden] [ref=e8]: 未
        - generic [ref=e9]: 未命名项目
      - button "折叠任务侧栏" [expanded] [ref=e12]
    - button "首页" [ref=e17]
    - region "对话" [ref=e22]:
      - generic [ref=e23]:
        - button "折叠对话列表" [expanded] [ref=e24]:
          - generic [ref=e27]: 对话
          - generic [ref=e28]: "0"
        - button "新建对话" [ref=e29]
        - generic [ref=e32]: 搜索对话
        - button "搜索对话" [ref=e33]
        - generic [aria-hidden]:
          - searchbox
          - button
      - generic [ref=e37]:
        - generic [ref=e38]:
          - generic [ref=e39]: 状态
          - combobox "任务归档筛选" [ref=e41]:
            - option "进行中" [selected]
            - option "已归档"
            - option "全部"
        - navigation "当前项目的创作任务" [ref=e42]:
          - status [ref=e43]: 还没有对话
    - navigation "项目内容" [ref=e45]:
      - button "文稿" [pressed] [ref=e46] [cursor=pointer]:
        - generic [ref=e51]: "13"
      - button "故事资料" [ref=e52] [cursor=pointer]
      - button "图谱" [ref=e58] [cursor=pointer]
      - button "蓝图" [ref=e63] [cursor=pointer]
      - button "交付" [ref=e68] [cursor=pointer]
    - button "设置" [ref=e74]
  - generic [ref=e80]:
    - region "当前任务对话" [ref=e82]:
      - generic [ref=e83]: 项目 default
      - generic [ref=e84]:
        - button "打开文稿" [ref=e85]
        - button "更多" [ref=e90]
      - generic [ref=e96]:
        - generic [ref=e99]:
          - heading "今天，想把故事推进到哪一步？" [level=1] [ref=e100]
          - paragraph [ref=e101]: 描述你的创作目标，或从下面选一个方向开始。
        - generic [ref=e104]:
          - textbox "创作要求" [ref=e106]:
            - /placeholder: 说明这一章你想要什么
          - generic [ref=e107]:
            - generic [ref=e108]:
              - button "添加附件" [ref=e109]
              - button "授权模式：帮我批准" [disabled] [ref=e113]
              - button "管理自动参考范围" [disabled]
              - button "本次知识范围：作者" [ref=e118]:
                - generic [ref=e122]: 作者
            - generic [ref=e124]: 模型
            - generic [ref=e125]:
              - generic [ref=e126]:
                - progressbar "上下文使用" [ref=e127]
                - tooltip "上下文容量未知"
              - button "打开模型设置" [ref=e131]:
                - status "模型" [ref=e132]: 未配置模型
              - button "发送" [disabled]
        - region "创作起步提示" [ref=e135]:
          - heading "可以从这里开始" [level=2] [ref=e136]
          - region "接着写" [ref=e138]:
            - button "继续写作：第一章" [ref=e139]:
              - generic [ref=e143]:
                - generic [ref=e144]: 继续写作
                - generic "手改章节-作者手改章节正文真的写进.md" [ref=e145]: 第一章
            - button "查看蓝图" [ref=e146]
          - generic [ref=e150]:
            - button "启动工作流：按蓝图写章节" [ref=e151]:
              - generic [ref=e159]:
                - generic [ref=e160]: 按蓝图写章节
                - generic [ref=e161]: 先读章节蓝图和相关设定，再起草正文
            - button "启动工作流：审校并修订章节" [ref=e162]:
              - generic [ref=e173]:
                - generic [ref=e174]: 审校并修订章节
                - generic [ref=e175]: 先列问题和依据，再按我的选择继续修订
            - button "启动工作流：资料全量盘点" [ref=e176]:
              - generic [ref=e187]:
                - generic [ref=e188]: 资料全量盘点
                - generic [ref=e189]: 分批核对资料与时间状态，逐批记录已覆盖和待处理项
        - region "章节活动" [ref=e190]:
          - generic [ref=e191]:
            - generic [ref=e192]:
              - heading "章节活动" [level=2] [ref=e193]
              - paragraph [ref=e194]: 统计已写入正文的改动，包含手动修改；空白章节和提案不计。
            - group "章节活动统计方式" [ref=e195]:
              - button "每天" [pressed] [ref=e196]
              - button "每周" [ref=e197]
              - button "累计总量" [ref=e198]
          - generic [ref=e199]:
            - img "过去约一年的每日章节正文改动热力图。悬停方格可查看当天的修改次数和涉及章节。" [ref=e200]
            - generic [aria-hidden] [ref=e572]:
              - generic [ref=e573]: 12月
              - generic [ref=e574]: 1月
              - generic [ref=e575]: 2月
              - generic [ref=e576]: 3月
              - generic [ref=e577]: 4月
              - generic [ref=e578]: 5月
              - generic [ref=e579]: 6月
              - generic [ref=e580]: 7月
              - generic [ref=e581]: 8月
              - generic [ref=e582]: 9月
              - generic [ref=e583]: 10月
              - generic [ref=e584]: 11月
    - separator "调整文稿工作区宽度" [ref=e585]
    - region "文稿工作区" [ref=e587]:
      - generic [ref=e588]:
        - button "收起草稿树" [expanded] [ref=e589]
        - heading "文稿" [level=2] [ref=e593]
        - generic [ref=e594]:
          - button "预览" [disabled] [ref=e595]
          - button "保存" [disabled]
          - button "放大" [ref=e596]
          - group [ref=e597]:
            - button "文稿更多选项" [ref=e598] [cursor=pointer]: 更多
          - button "收起文稿工作区" [ref=e599] [cursor=pointer]: 收起
      - generic [ref=e600]:
        - generic [ref=e602]:
          - generic [ref=e603]:
            - generic [ref=e604]:
              - generic [ref=e605]:
                - generic [ref=e606]: 按名称查找文件
                - group [ref=e607]:
                  - searchbox "按名称查找文件" [ref=e610]
                  - button "清空搜索" [ref=e611]
              - button "新建文稿或目录" [ref=e614] [cursor=pointer]
              - button "刷新" [active] [ref=e615] [cursor=pointer]
            - button "导出全部" [ref=e617] [cursor=pointer]
          - paragraph [ref=e618]: 输入即时按名称筛选，回车向服务端查全文。
          - tree "项目文件" [ref=e619]:
            - group [ref=e620]:
              - treeitem "plugins plugins 的操作菜单" [level=1] [ref=e621]:
                - generic "plugins" [ref=e626]
                - button "plugins 的操作菜单" [ref=e628] [cursor=pointer]: ⋯
            - group [ref=e629]:
              - treeitem "新文件夹 新文件夹 的操作菜单" [level=1] [ref=e630]:
                - generic "新文件夹" [ref=e635]
                - button "新文件夹 的操作菜单" [ref=e637] [cursor=pointer]: ⋯
            - group [ref=e638]:
              - treeitem "新文件夹 2 新文件夹 2 的操作菜单" [level=1] [ref=e639]:
                - generic "新文件夹 2" [ref=e644]
                - button "新文件夹 2 的操作菜单" [ref=e646] [cursor=pointer]: ⋯
            - treeitem "lazy-editor-1793936367677 lazy-editor-1793936367677 的操作菜单" [level=1] [ref=e648]:
              - generic "lazy-editor-1793936367677.md" [ref=e653]: lazy-editor-1793936367677
              - button "lazy-editor-1793936367677 的操作菜单" [ref=e655] [cursor=pointer]: ⋯
            - treeitem "伏笔-thesearchbox 伏笔-thesearchbox 的操作菜单" [level=1] [ref=e657]:
              - generic "伏笔-thesearchbox.md" [ref=e662]: 伏笔-thesearchbox
              - button "伏笔-thesearchbox 的操作菜单" [ref=e664] [cursor=pointer]: ⋯
            - treeitem "保留本地-保留我的这一版后重新按新 保留本地-保留我的这一版后重新按新 的操作菜单" [level=1] [ref=e666]:
              - generic "保留本地-保留我的这一版后重新按新.md" [ref=e671]: 保留本地-保留我的这一版后重新按新
              - button "保留本地-保留我的这一版后重新按新 的操作菜单" [ref=e673] [cursor=pointer]: ⋯
            - treeitem "外部-外部改过这个文件且本地未 外部-外部改过这个文件且本地未 的操作菜单" [level=1] [ref=e675]:
              - generic "外部-外部改过这个文件且本地未.md" [ref=e680]: 外部-外部改过这个文件且本地未
              - button "外部-外部改过这个文件且本地未 的操作菜单" [ref=e682] [cursor=pointer]: ⋯
            - treeitem "导入-creatingafol 导入-creatingafol 的操作菜单" [level=1] [ref=e684]:
              - generic "导入-creatingafol.md" [ref=e689]: 导入-creatingafol
              - button "导入-creatingafol 的操作菜单" [ref=e691] [cursor=pointer]: ⋯
            - treeitem "干净吸收-本地没有未保存内容时外部 干净吸收-本地没有未保存内容时外部 的操作菜单" [level=1] [ref=e693]:
              - generic "干净吸收-本地没有未保存内容时外部.md" [ref=e698]: 干净吸收-本地没有未保存内容时外部
              - button "干净吸收-本地没有未保存内容时外部 的操作菜单" [ref=e700] [cursor=pointer]: ⋯
            - treeitem "手改章节-作者手改章节正文真的写进 手改章节-作者手改章节正文真的写进 的操作菜单" [level=1] [ref=e702]:
              - generic "手改章节-作者手改章节正文真的写进.md" [ref=e707]: 手改章节-作者手改章节正文真的写进
              - button "手改章节-作者手改章节正文真的写进 的操作菜单" [ref=e709] [cursor=pointer]: ⋯
            - treeitem "改名后 改名后 的操作菜单" [level=1] [ref=e711]:
              - generic "改名后.md" [ref=e716]: 改名后
              - button "改名后 的操作菜单" [ref=e718] [cursor=pointer]: ⋯
            - treeitem "断网-断网时草稿保留重新联网后 断网-断网时草稿保留重新联网后 的操作菜单" [level=1] [ref=e720]:
              - generic "断网-断网时草稿保留重新联网后.md" [ref=e725]: 断网-断网时草稿保留重新联网后
              - button "断网-断网时草稿保留重新联网后 的操作菜单" [ref=e727] [cursor=pointer]: ⋯
            - treeitem "新建即命名-新建文稿建出来就进重命名 新建即命名-新建文稿建出来就进重命名 的操作菜单" [level=1] [ref=e729]:
              - generic "新建即命名-新建文稿建出来就进重命名.md" [ref=e734]: 新建即命名-新建文稿建出来就进重命名
              - button "新建即命名-新建文稿建出来就进重命名 的操作菜单" [ref=e736] [cursor=pointer]: ⋯
            - treeitem "种子-afiletheback 种子-afiletheback 的操作菜单" [level=1] [ref=e738]:
              - generic "种子-afiletheback.md" [ref=e743]: 种子-afiletheback
              - button "种子-afiletheback 的操作菜单" [ref=e745] [cursor=pointer]: ⋯
            - treeitem "迟到-保存还在路上时继续输入旧 迟到-保存还在路上时继续输入旧 的操作菜单" [level=1] [ref=e747]:
              - generic "迟到-保存还在路上时继续输入旧.md" [ref=e752]: 迟到-保存还在路上时继续输入旧
              - button "迟到-保存还在路上时继续输入旧 的操作菜单" [ref=e754] [cursor=pointer]: ⋯
          - button "回收区（1）" [ref=e756] [cursor=pointer]
        - region "文稿起步提示" [ref=e758]:
          - generic [ref=e759]:
            - heading "从一份文稿开始" [level=2] [ref=e764]
            - paragraph [ref=e765]: 从左侧目录打开文稿，或通过目录上方的「＋」新建、导入 Markdown 文稿。
```

# Test source

```ts
  249 |   await page.getByRole('button', { name: '新建文稿或目录' }).click();
  250 |   for (const label of ['新建文稿', '新建目录', '导入文件…']) {
  251 |     const box = await page.getByRole('menuitem', { name: label }).boundingBox();
  252 |     expect(box, label).not.toBeNull();
  253 |     expect(box!.height, label).toBeLessThanOrEqual(30);
  254 |   }
  255 |   await page.keyboard.press('Escape');
  256 |   await page.getByRole('button', { name: '新建文稿或目录' }).click();
  257 | });
  258 | 
  259 | test('the search box asks the server for content matches and can open one', async ({ page, request }) => {
  260 |   const needle = `水声-${stamp}`;
  261 |   const created = await request.post(`/api/notes/${encodeURIComponent(`伏笔-${stamp}.md`)}?project_id=${project}`, {
  262 |     data: {
  263 |       content: `# 伏笔\n${needle} 在河面上\n`,
  264 |       if_absent: true,
  265 |       operation_id: `pw-search-${stamp}`,
  266 |     },
  267 |   });
  268 |   expect(created.status()).toBe(200);
  269 | 
  270 |   await openWorkspace(page);
  271 |   // The name filter cannot find it: the text is inside the file, not in its name.
  272 |   const box = page.getByRole('searchbox', { name: '按名称查找文件' });
  273 |   await box.fill(needle);
  274 |   await expect(page.getByRole('treeitem')).toHaveCount(0);
  275 | 
  276 |   await box.press('Enter');
  277 |   const hit = page.getByRole('button', { name: new RegExp(`伏笔-${stamp}\\.md`) });
  278 |   await expect(hit).toBeVisible();
  279 |   // The server marks the match with <mark>; the workspace must show it as text.
  280 |   await expect(page.getByLabel('全文匹配').locator('mark')).toHaveCount(0);
  281 |   expect(await hit.textContent()).toContain(needle);
  282 | 
  283 |   await hit.click();
  284 |   await expect(page.getByRole('textbox', { name: '文档正文' })).toHaveText(new RegExp(needle));
  285 | });
  286 | 
  287 | test('a leaf deletes without asking, and nothing in the flow errors', async ({ page, request }) => {
  288 |   const bad: string[] = [];
  289 |   page.on('response', (response) => {
  290 |     // A non-empty delete *expects* a 409: that answer is what the dialog renders.
  291 |     const expectedConflict = response.status() === 409 && response.url().includes('/documents/trash');
  292 |     if (response.status() >= 400 && !expectedConflict) bad.push(`${response.status()} ${response.url()}`);
  293 |   });
  294 |   const consoleErrors: string[] = [];
  295 |   page.on('console', (message) => {
  296 |     if (message.type() === 'error') consoleErrors.push(message.text());
  297 |   });
  298 | 
  299 |   await seedNote(request, `单文件-${stamp}`);
  300 |   await openWorkspace(page);
  301 |   const row = page.getByRole('treeitem', { name: /单文件/ });
  302 |   await expect(row).toBeVisible();
  303 |   await row.press('Delete');
  304 | 
  305 |   // A single document has no children to warn about, so it goes straight to the trash.
  306 |   await expect(page.getByRole('treeitem', { name: /单文件/ })).toHaveCount(0);
  307 |   await expect(page.getByRole('alertdialog', { name: '移入回收区？' })).toHaveCount(0);
  308 |   const listing = await (await request.get(`/api/notes?project_id=${project}`)).json();
  309 |   expect(listing.notes.map((item: { path: string }) => item.path)).not.toContain(`单文件-${stamp}.md`);
  310 | 
  311 |   expect(bad).toEqual([]);
  312 |   expect(consoleErrors).toEqual([]);
  313 | });
  314 | 
  315 | test('新建文稿：建出来就进重命名态，命名之后服务端真有一份文稿（Figma 016）', async ({ page, request }) => {
  316 |   await openWorkspace(page);
  317 |   const name = `新建即命名-${stamp}`;
  318 | 
  319 |   await page.getByRole('button', { name: '新建文稿或目录' }).click();
  320 |   await page.getByRole('menuitem', { name: '新建文稿' }).click();
  321 | 
  322 |   // 建完立刻进重命名态：输入框里是临时名，作者不用去树里找那一条。
  323 |   const input = page.getByRole('textbox', { name: '新的名称' });
  324 |   await expect(input).toBeVisible();
  325 |   await expect(input).toHaveValue(/未命名文稿/);
  326 | 
  327 |   await input.fill(name);
  328 |   await input.press('Enter');
  329 | 
  330 |   // 服务端那一侧真有一份文稿，而且只有这一份叫这个名字。
  331 |   await expect(async () => {
  332 |     const listed = await (await request.get(`/api/notes?project_id=${project}`)).json();
  333 |     const matches = (listed.notes ?? []).filter((note: { path: string }) => note.path === `${name}.md`);
  334 |     expect(matches).toHaveLength(1);
  335 |   }).toPass({ timeout: 10_000 });
  336 |   await expect(page.getByRole('treeitem', { name: new RegExp(name) })).toBeVisible();
  337 | });
  338 | 
  339 | test('草稿树：展开时按比例占 216px，收起后宽度还给正文（Figma 017）', async ({ page }) => {
  340 |   await page.setViewportSize({ width: 1440, height: 900 });
  341 |   await openWorkspace(page);
  342 |   await page.getByRole('button', { name: '刷新', exact: true }).click();
  343 | 
  344 |   const tree = page.getByTestId('dock-tree');
  345 |   await expect(tree).toBeVisible();
  346 |   const expanded = await tree.boundingBox();
  347 |   expect(expanded, '草稿树没有几何尺寸').not.toBeNull();
  348 |   // 文稿栏默认 676（1176 × 0.575），216 是设计给这一档的比例宽度。
> 349 |   expect(Math.round(expanded!.width)).toBe(216);
      |                                       ^ Error: expect(received).toBe(expected) // Object.is equality
  350 | 
  351 |   await page.getByRole('button', { name: '收起草稿树' }).click();
  352 |   await expect(page.getByTestId('dock-tree')).toHaveCount(0);
  353 |   // 收起的入口还在（不然作者找不回来）。
  354 |   const expand = page.getByRole('button', { name: '展开草稿树' });
  355 |   await expect(expand).toBeVisible();
  356 |   await expand.click();
  357 |   await expect(page.getByTestId('dock-tree')).toBeVisible();
  358 | });
  359 | 
```