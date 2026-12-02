# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: perf-budget.spec.ts >> T20 性能门禁（§10.3） >> 1000 个 MD 的树：展开文稿与输入反馈的 P95
- Location: browser-tests/perf-budget.spec.ts:107:3

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByRole('tree', { name: '项目文件' })
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" getByRole('tree', { name: '项目文件' }) with timeout 5000ms
  - waiting for getByRole('tree', { name: '项目文件' })

```

```yaml
- complementary "项目与创作任务":
  - button "切换项目": 未命名项目
  - button "折叠任务侧栏" [expanded]
  - button "首页"
  - region "对话":
    - button "折叠对话列表" [expanded]: 对话 0
    - button "新建对话"
    - text: 搜索对话
    - button "搜索对话"
    - text: 状态
    - combobox "任务归档筛选":
      - option "进行中" [selected]
      - option "已归档"
      - option "全部"
    - navigation "当前项目的创作任务":
      - status: 还没有对话
  - navigation "项目内容":
    - button "文稿" [pressed]
    - button "故事资料"
    - button "图谱"
    - button "蓝图"
    - button "交付"
  - button "设置"
- region "当前任务对话":
  - text: 项目 default
  - button "打开文稿"
  - button "更多"
  - heading "今天，想把故事推进到哪一步？" [level=1]
  - paragraph: 描述你的创作目标，或从下面选一个方向开始。
  - textbox "创作要求":
    - /placeholder: 说明这一章你想要什么
  - button "添加附件"
  - button "授权模式：帮我批准" [disabled]
  - button "管理自动参考范围" [disabled]
  - button "本次知识范围：作者": 作者 本次知识范围：作者
  - text: 模型
  - progressbar "上下文使用"
  - tooltip "上下文容量未知"
  - button "打开模型设置":
    - status "模型": 未配置模型
  - button "发送" [disabled]
  - region "创作起步提示":
    - heading "可以从这里开始" [level=2]
    - region "接着写":
      - button "继续写作：章节-0000.md": 继续写作 章节-0000.md
      - button "查看蓝图"
    - button "启动工作流：按蓝图写章节": 按蓝图写章节 先读章节蓝图和相关设定，再起草正文
    - button "启动工作流：审校并修订章节": 审校并修订章节 先列问题和依据，再按我的选择继续修订
    - button "启动工作流：资料全量盘点": 资料全量盘点 分批核对资料与时间状态，逐批记录已覆盖和待处理项
  - region "章节活动":
    - heading "章节活动" [level=2]
    - paragraph: 统计已写入正文的改动，包含手动修改；空白章节和提案不计。
    - group "章节活动统计方式":
      - button "每天" [pressed]
      - button "每周"
      - button "累计总量"
    - img "过去约一年的每日章节正文改动热力图。悬停方格可查看当天的修改次数和涉及章节。"
    - paragraph: 还没有已写入的章节正文改动。
- separator "调整文稿工作区宽度"
- region "文稿工作区":
  - button "展开草稿树" [pressed]
  - heading "文稿" [level=2]
  - button "预览"
  - button "保存"
  - button "放大"
  - group:
    - button "文稿更多选项": 更多
  - button "收起文稿工作区": 收起
  - list "已打开文档":
    - listitem:
      - button "perf/章节-0000.md" [pressed]: 章节-0000
      - button "关闭 perf/章节-0000.md": ×
  - heading "章节-0000" [level=3]
  - paragraph: perf/章节-0000.md
  - textbox "文档正文"
  - status: 已同步 · 7 词 / 9 字
```

# Test source

```ts
  48  | 
  49  | async function waitForHealth(seconds: number): Promise<void> {
  50  |   const deadline = Date.now() + seconds * 1000;
  51  |   while (Date.now() < deadline) {
  52  |     try {
  53  |       const response = await api.get('/health');
  54  |       if (response.ok()) return;
  55  |     } catch {
  56  |       // still booting
  57  |     }
  58  |     await new Promise((resolve) => setTimeout(resolve, 250));
  59  |   }
  60  |   throw new Error(`perf backend never answered on ${ORIGIN}`);
  61  | }
  62  | 
  63  | test.beforeAll(async () => {
  64  |   server = spawn(
  65  |     backendPython(repoRoot),
  66  |     ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(PORT), '--log-level', 'warning'],
  67  |     {
  68  |       cwd: repoRoot,
  69  |       env: {
  70  |         ...process.env,
  71  |         NOTES_DIR: vault,
  72  |         PLUGINS_DIR: join(vault, 'plugins'),
  73  |         AUTHENTICATION_ENABLED: 'false',
  74  |         PYDANTIC_AI_NO_BANNER: '1',
  75  |         STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
  76  |         OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
  77  |       },
  78  |       stdio: 'ignore',
  79  |     },
  80  |   );
  81  |   api = await apiRequest.newContext({ baseURL: ORIGIN, extraHTTPHeaders: { accept: 'application/json' } });
  82  |   await waitForHealth(90);
  83  |   project = (await (await api.get('/api/config')).json()).story.projectId;
  84  | });
  85  | 
  86  | test.afterAll(async () => {
  87  |   await api?.dispose();
  88  |   server?.kill('SIGTERM');
  89  | });
  90  | 
  91  | async function importBulkTree(): Promise<void> {
  92  |   for (let start = 0; start < DOCS; start += 500) {
  93  |     const items = Array.from({ length: Math.min(500, DOCS - start) }, (_, offset) => {
  94  |       const index = start + offset;
  95  |       return { path: `perf/章节-${String(index).padStart(4, '0')}.md`, content: `# 章节 ${index}\n\n正文若干。\n` };
  96  |     });
  97  |     const response = await api.post(`/api/documents/import?project_id=${project}`, {
  98  |       data: { batch_id: `perf-batch-${start}`, items },
  99  |     });
  100 |     expect(response.status()).toBe(200);
  101 |     const body = await response.json();
  102 |     expect(body.imported + body.skipped).toBe(items.length);
  103 |   }
  104 | }
  105 | 
  106 | test.describe('T20 性能门禁（§10.3）', () => {
  107 |   test('1000 个 MD 的树：展开文稿与输入反馈的 P95', async ({ page, browserName }) => {
  108 |     test.setTimeout(240_000);
  109 |     await importBulkTree();
  110 |     const listed = await api.get(`/api/documents?project_id=${project}&limit=2000`);
  111 |     expect((await listed.json()).total).toBe(DOCS);
  112 | 
  113 |     await page.setViewportSize({ width: 1600, height: 900 });
  114 |     const loadStart = Date.now();
  115 |     await page.goto(`${ORIGIN}/`);
  116 |     await page.getByRole('button', { name: '打开文稿' }).click();
  117 |     const tree = page.getByRole('tree', { name: '项目文件' });
  118 |     await expect(tree).toBeVisible();
  119 |     await expect(page.getByRole('treeitem').first()).toBeVisible();
  120 |     const treeLoadMs = Date.now() - loadStart;
  121 | 
  122 |     // 1000 个文件都在 `perf/` 目录下：折叠时树只有 1 行，展开才是要测的形状。
  123 |     const expandStart = Date.now();
  124 |     await page.getByRole('treeitem', { name: /perf/ }).click();
  125 |     const rows = page.getByRole('treeitem');
  126 |     await page.getByRole('treeitem', { name: /章节-0999/ }).waitFor({ state: 'attached', timeout: 20_000 });
  127 |     const expandMs = Date.now() - expandStart;
  128 |     expect(await rows.count()).toBeGreaterThanOrEqual(DOCS);
  129 | 
  130 |     // 没有虚拟化：末行是滚出来的，滚到底要还能立刻点到它。
  131 |     const scrollStart = Date.now();
  132 |     await page.getByRole('treeitem', { name: /章节-0999/ }).scrollIntoViewIfNeeded();
  133 |     await expect(page.getByRole('treeitem', { name: /章节-0999/ })).toBeInViewport();
  134 |     const scrollToEndMs = Date.now() - scrollStart;
  135 |     console.log(`[perf] treeLoadMs=${treeLoadMs} expand1000Ms=${expandMs} scrollToEndMs=${scrollToEndMs}`);
  136 | 
  137 |     // 热态：第一轮不算进样本，先让编辑器与虚拟列表各热一次。
  138 |     await page.getByRole('treeitem', { name: /章节-0000/ }).click();
  139 |     await expect(page.getByRole('textbox', { name: '文档正文' })).toBeVisible();
  140 |     await page.getByRole('button', { name: '收起文稿工作区' }).click();
  141 | 
  142 |     const openSamples: number[] = [];
  143 |     for (let sample = 1; sample <= OPEN_SAMPLES; sample += 1) {
  144 |       const index = sample * 37;
  145 |       const path = `perf/章节-${String(index).padStart(4, '0')}.md`;
  146 |       const heading = `章节 ${index}`;
  147 |       await page.getByRole('button', { name: '打开文稿' }).click();
> 148 |       await expect(tree).toBeVisible();
      |                          ^ Error: expect(locator).toBeVisible() failed
  149 |       // Measure inside the browser from the actual pointer event to the requested
  150 |       // document appearing in CodeMirror. Locator resolution for an accessible name
  151 |       // across 1,000 rows is Playwright harness work, and waiting for a visible editor
  152 |       // can return on the previously active document before this GET has completed.
  153 |       const openMeasurement = page.evaluate(({ targetPath, targetHeading }) => new Promise<number>((resolve, reject) => {
  154 |         const editor = document.querySelector('.cm-content');
  155 |         if (!editor) {
  156 |           reject(new Error('编辑器还没挂载'));
  157 |           return;
  158 |         }
  159 |         let startedAt = 0;
  160 |         const finish = (error?: Error) => {
  161 |           window.clearTimeout(timeout);
  162 |           document.removeEventListener('pointerdown', onPointerDown, true);
  163 |           observer.disconnect();
  164 |           if (error) reject(error);
  165 |           else resolve(performance.now() - startedAt);
  166 |         };
  167 |         const onPointerDown = (event: PointerEvent) => {
  168 |           const row = (event.target as Element | null)?.closest<HTMLElement>(
  169 |             '[role="treeitem"][data-path]',
  170 |           );
  171 |           if (row?.dataset.path === targetPath) startedAt = performance.now();
  172 |         };
  173 |         const observer = new MutationObserver(() => {
  174 |           if (startedAt && editor.textContent?.includes(targetHeading)) finish();
  175 |         });
  176 |         const timeout = window.setTimeout(
  177 |           () => finish(new Error(`文稿 ${targetPath} 未在 10 秒内显示`)),
  178 |           10_000,
  179 |         );
  180 |         observer.observe(editor, { childList: true, characterData: true, subtree: true });
  181 |         document.addEventListener('pointerdown', onPointerDown, true);
  182 |       }), { targetPath: path, targetHeading: heading });
  183 |       await page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`).click();
  184 |       openSamples.push(await openMeasurement);
  185 |       await expect(page.getByRole('textbox', { name: '文档正文' })).toContainText(heading);
  186 |       await page.getByRole('button', { name: '收起文稿工作区' }).click();
  187 |     }
  188 | 
  189 |     // 输入反馈按 §10.3 的固定数据集测：十万中文字符的那一篇，而不是几十行的小文件。
  190 |     const bigName = '十万字草稿';
  191 |     const bigContent = `# ${bigName}\n\n${'夜' .repeat(100_000)}`;
  192 |     const seeded = await api.post(`/api/notes/${encodeURIComponent(`${bigName}.md`)}?project_id=${project}`, {
  193 |       data: { content: bigContent, if_absent: true, operation_id: 'perf-big-doc' },
  194 |     });
  195 |     expect(seeded.status()).toBe(200);
  196 | 
  197 |     // 上一段每次取样都把工作区收起过，这里重新展开再刷新列表。
  198 |     await page.getByRole('button', { name: '打开文稿' }).click();
  199 |     await tree.waitFor();
  200 |     await page.getByRole('button', { name: '刷新' }).click();
  201 |     await expect(page.getByRole('treeitem', { name: new RegExp(bigName) })).toBeVisible();
  202 | 
  203 |     // 热态展开：大文档与小文档来回切，每次切换算一次"展开文稿"的耗时。
  204 |     const bigOpenSamples: number[] = [];
  205 |     const small = page.getByRole('treeitem', { name: /章节-0005/ });
  206 |     const big = page.getByRole('treeitem', { name: new RegExp(bigName) });
  207 |     const editorLocator = page.getByRole('textbox', { name: '文档正文' });
  208 |     for (let round = 0; round < 3; round += 1) {
  209 |       await small.click();
  210 |       await editorLocator.waitFor({ state: 'visible' });
  211 |       const start0 = Date.now();
  212 |       await big.click();
  213 |       await editorLocator.waitFor({ state: 'visible' });
  214 |       bigOpenSamples.push(Date.now() - start0);
  215 |     }
  216 | 
  217 |     const editor = editorLocator;
  218 |     await expect(editor).toBeVisible();
  219 |     await editor.click();
  220 |     // 输入反馈必须量在**页内**：keydown 落地到编辑器 DOM 真被改动的差值。走 CDP 的
  221 |     // "按键→下一次 rAF" 量出来的是注入往返 + 一帧的量化（这台机器上实测 ~45-50ms），
  222 |     // 那个数字既不是作者手感也分不清文档大小，只能当链路开销报出来。
  223 |     const installFeedbackProbe = () =>
  224 |       page.evaluate(() => {
  225 |         const content = document.querySelector('.cm-content');
  226 |         if (!content) throw new Error('编辑器还没挂载');
  227 |         const host = (content as HTMLElement).closest('.cm-editor') ?? content;
  228 |         const marks: number[] = [];
  229 |         (window as unknown as { __feedbackMarks: number[] }).__feedbackMarks = marks;
  230 |         let pending = 0;
  231 |         host.addEventListener(
  232 |           'keydown',
  233 |           () => {
  234 |             pending = performance.now();
  235 |           },
  236 |           true,
  237 |         );
  238 |         new MutationObserver(() => {
  239 |           if (pending) {
  240 |             marks.push(performance.now() - pending);
  241 |             pending = 0;
  242 |           }
  243 |         }).observe(content, { childList: true, characterData: true, subtree: true });
  244 |       });
  245 |     const readFeedback = () =>
  246 |       page.evaluate(
  247 |         () => [...((window as unknown as { __feedbackMarks: number[] }).__feedbackMarks ?? [])],
  248 |       );
```