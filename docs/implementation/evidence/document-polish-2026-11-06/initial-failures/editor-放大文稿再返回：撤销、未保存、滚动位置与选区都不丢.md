# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: editor.spec.ts >> 放大文稿再返回：撤销、未保存、滚动位置与选区都不丢
- Location: browser-tests/editor.spec.ts:194:1

# Error details

```
Test timeout of 30000ms exceeded.
```

```
Error: locator.dblclick: Test timeout of 30000ms exceeded.
Call log:
  - waiting for getByText('第 42 行 静水', { exact: true })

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
        - generic [ref=e51]: "18"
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
            - button "继续写作：放大-放大文稿再返回撤销未保存.md" [ref=e139]:
              - generic [ref=e143]:
                - generic [ref=e144]: 继续写作
                - generic "放大-放大文稿再返回撤销未保存.md" [ref=e145]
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
        - button "展开草稿树" [pressed] [ref=e589]
        - heading "文稿" [level=2] [ref=e593]
        - generic [ref=e594]:
          - button "预览" [ref=e595]
          - button "保存" [ref=e596] [cursor=pointer]
          - button "放大" [ref=e597]
          - group [ref=e598]:
            - button "文稿更多选项" [ref=e599] [cursor=pointer]: 更多
          - button "收起文稿工作区" [ref=e600] [cursor=pointer]: 收起
      - list "已打开文档" [ref=e601]:
        - listitem [ref=e602]:
          - generic [ref=e603]:
            - button "放大-放大文稿再返回撤销未保存.md" [pressed] [ref=e604] [cursor=pointer]:
              - generic "放大-放大文稿再返回撤销未保存.md" [ref=e605]: 放大-放大文稿再返回撤销未保存
            - button "关闭 放大-放大文稿再返回撤销未保存.md" [ref=e606] [cursor=pointer]: ×
      - generic [ref=e608]:
        - generic [ref=e610]:
          - heading "放大-放大文稿再返回撤销未保存" [level=3] [ref=e611]
          - paragraph [ref=e612]: 放大-放大文稿再返回撤销未保存.md
        - textbox "文档正文" [active] [ref=e617]:
          - generic [ref=e618]: 第 1 行 静水
          - generic [ref=e619]: 第 2 行 静水
          - generic [ref=e620]: 第 3 行 静水
          - generic [ref=e621]: 第 4 行 静水
          - generic [ref=e622]: 第 5 行 静水
          - generic [ref=e623]: 第 6 行 静水
          - generic [ref=e624]: 第 7 行 静水
          - generic [ref=e625]: 第 8 行 静水（作者补的一句）
          - generic [ref=e626]: 第 9 行 静水
          - generic [ref=e627]: 第 10 行 静水
          - generic [ref=e628]: 第 11 行 静水
          - generic [ref=e629]: 第 12 行 静水
          - generic [ref=e630]: 第 13 行 静水
          - generic [ref=e631]: 第 14 行 静水
          - generic [ref=e632]: 第 15 行 静水
          - generic [ref=e633]: 第 16 行 静水
          - generic [ref=e634]: 第 17 行 静水
          - generic [ref=e635]: 第 18 行 静水
          - generic [ref=e636]: 第 19 行 静水
          - generic [ref=e637]: 第 20 行 静水
          - generic [ref=e638]: 第 21 行 静水
          - generic [ref=e639]: 第 22 行 静水
          - generic [ref=e640]: 第 23 行 静水
          - generic [ref=e641]: 第 24 行 静水
          - generic [ref=e642]: 第 25 行 静水
          - generic [ref=e643]: 第 26 行 静水
          - generic [ref=e644]: 第 27 行 静水
          - generic [ref=e645]: 第 28 行 静水
          - generic [ref=e646]: 第 29 行 静水
          - generic [ref=e647]: 第 30 行 静水
          - generic [ref=e648]: 第 31 行 静水
          - generic [ref=e649]: 第 32 行 静水
          - generic [ref=e650]: 第 33 行 静水
          - generic [ref=e651]: 第 34 行 静水
          - generic [ref=e652]: 第 35 行 静水
          - generic [ref=e653]: 第 36 行 静水
          - generic [ref=e654]: 第 37 行 静水
          - generic [ref=e655]: 第 38 行 静水
          - generic [ref=e656]: 第 39 行 静水
        - status [ref=e658]:
          - generic [ref=e659]: 已保存 11:40:34
          - generic [ref=e660]: ·
          - generic [ref=e661]: 456 词 / 539 字
```

# Test source

```ts
  110 |   await cdp.send('Input.insertText', { text: '你好' });
  111 |   await expect(editor).toHaveText('你好');
  112 | 
  113 |   // The caret came out of the composition at the end, so the next key continues
  114 |   // the sentence instead of landing at position 0.
  115 |   await cdp.send('Input.insertText', { text: '，世界' });
  116 |   await expect(editor).toHaveText('你好，世界');
  117 |   await expect(page.getByRole('status').filter({ hasText: '5 字' })).toBeVisible();
  118 |   await expect(page.getByRole('button', { name: new RegExp(name) })).toBeTruthy();
  119 | 
  120 |   // And none of it reached the file: only 保存 writes.
  121 |   expect(await serverContent(request, name)).toBe('');
  122 | });
  123 | 
  124 | test('列表续行与退出，全部走真实按键', async ({ page, request }) => {
  125 |   const { name, editor } = await seedAndOpen(page, request, '', '列表');
  126 |   await editor.click();
  127 |   await page.keyboard.type('- 第一条');
  128 |   await page.keyboard.press('Enter');
  129 |   await page.keyboard.type('第二条');
  130 |   await page.keyboard.press('Enter');
  131 |   await expect(editor).toHaveText(/第一条[\s\S]*第二条/);
  132 | 
  133 |   // An Enter on the empty marker ends the list: the caret stays on the line and
  134 |   // the bullet disappears, so a fourth "- " is never added.
  135 |   await page.keyboard.press('Enter');
  136 |   await expect(page.locator('.cm-line')).toHaveCount(3);
  137 | 
  138 |   await page.keyboard.type('1. 第一步');
  139 |   await page.keyboard.press('Enter');
  140 |   await page.keyboard.type('第二步');
  141 |   await page.keyboard.press('Enter');
  142 |   await page.keyboard.press('Enter');
  143 | 
  144 |   // A blockquote keeps its prefix, and a list marker inside it must not be
  145 |   // doubled by CodeMirror's own newline indentation.
  146 |   await page.keyboard.type('> - 引用一项');
  147 |   await page.keyboard.press('Enter');
  148 | 
  149 |   // The buffer read back from the file is the authoritative text: innerText
  150 |   // renders a trailing empty line as an extra break, which is not document content.
  151 |   await page.getByRole('button', { name: '保存', exact: true }).click();
  152 |   // Either word is a pass: the autosave may have landed the same text first, and this
  153 |   // case is about the file, not about which of the two writers got there.
  154 |   await expect(page.getByRole('status').filter({ hasText: /已保存|已同步/ })).toBeVisible();
  155 |   expect(await serverContent(request, name)).toBe(
  156 |     '- 第一条\n- 第二条\n1. 第一步\n2. 第二步\n> - 引用一项\n> - ',
  157 |   );
  158 | });
  159 | 
  160 | test('切换标签不丢草稿和撤销历史', async ({ page, request }) => {
  161 |   const first = await seedAndOpen(page, request, '第一章原文', '标签一');
  162 |   await first.editor.click();
  163 |   await page.keyboard.type('写到一半');
  164 |   await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  165 | 
  166 |   const secondName = `标签二-${stamp}`;
  167 |   await request.post(`/api/notes/${encodeURIComponent(`${secondName}.md`)}?project_id=${project}`, {
  168 |     data: { content: '第二章原文\n', if_absent: true, operation_id: `pw-ed2-${stamp}` },
  169 |   });
  170 |   // The tree only re-reads when asked: an outside write must not move the author's view.
  171 |   await page.getByRole('button', { name: '刷新', exact: true }).click();
  172 |   await expect(page.getByRole('treeitem', { name: new RegExp(secondName) })).toBeVisible();
  173 |   await page.getByRole('treeitem', { name: new RegExp(secondName) }).click();
  174 |   const second = page.getByRole('textbox', { name: '文档正文' });
  175 |   await expect(second).toHaveText('第二章原文');
  176 | 
  177 |   // Back to the first tab: its draft and its undo stack both came with it.
  178 |   await page
  179 |     .getByRole('list', { name: '已打开文档' })
  180 |     .getByRole('button', { name: `${first.name}.md`, exact: true })
  181 |     .click();
  182 |   const editor = page.getByRole('textbox', { name: '文档正文' });
  183 |   await expect(editor).toHaveText(/写到一半/);
  184 |   await editor.click();
  185 |   // Mod, not Control: on macOS the undo chord is Cmd-Z, and CodeMirror resolves
  186 |   // the binding through the platform table just like a real editor does.
  187 |   await page.keyboard.press(chord('z'));
  188 |   await expect(editor).toHaveText('第一章原文');
  189 |   await page.keyboard.press(chord('y'));
  190 |   await page.keyboard.press(chord('z'));
  191 |   await expect(editor).toHaveText('第一章原文');
  192 | });
  193 | 
  194 | test('放大文稿再返回：撤销、未保存、滚动位置与选区都不丢', async ({ page, request }) => {
  195 |   // F06 验收里那句"调整宽度、最大化、收起/展开保留内容、撤销、选区、滚动及未保存状态"
  196 |   // 四个词都要有数：内容=缓冲区文本，撤销=Mod-Z 还能回到原文，未保存=那一格状态没说谎，
  197 |   // 滚动=作者看的那一行没被弹回顶部，选区=双击选中的那个词还在。
  198 |   const body = Array.from({ length: 90 }, (_, index) => `第 ${index + 1} 行 静水`).join(String.fromCharCode(10));
  199 |   const seeded = await seedAndOpen(page, request, body, '放大');
  200 |   await seeded.editor.click();
  201 |   await page.keyboard.type('（作者补的一句）');
  202 |   await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  203 | 
  204 |   await page.evaluate(() => {
  205 |     const scroller = document.querySelector('.cm-scroller');
  206 |     if (scroller) scroller.scrollTop = 1200;
  207 |   });
  208 |   // 双击选词：选区要能在放大/返回之后还在，CodeMirror 会把原生 selection 同步过去，
  209 |   // 所以这里量的是作者真的能"接着上一眼继续改"。
> 210 |   await page.getByText('第 42 行 静水', { exact: true }).dblclick();
      |                                                      ^ Error: locator.dblclick: Test timeout of 30000ms exceeded.
  211 |   const selected = await page.evaluate(() => window.getSelection()?.toString() ?? '');
  212 |   expect(selected).not.toBe('');
  213 | 
  214 |   const before = await seeded.editor.evaluate((node) => ({
  215 |     top: (node.closest('.cm-scroller') as HTMLElement).scrollTop,
  216 |     text: (node as HTMLElement).textContent?.slice(0, 40) ?? '',
  217 |   }));
  218 | 
  219 |   // `exact: true` 是必需的：不加它时「放大」还顺带匹配到界面上另外几处更长的标签
  220 |   // （Playwright 的名字匹配默认是子串），5 个命中会让这一刀砍在错的按钮上。
  221 |   const dock = page.getByRole('region', { name: '文稿工作区' });
  222 |   await dock.getByRole('button', { name: '放大', exact: true }).click();
  223 |   await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  224 |   await expect(page.getByRole('region', { name: '当前任务对话' })).toHaveCount(0);
  225 |   await dock.getByRole('button', { name: '返回任务', exact: true }).click();
  226 |   await expect(page.getByRole('region', { name: '当前任务对话' })).toBeVisible();
  227 | 
  228 |   const editor = page.getByRole('textbox', { name: '文档正文' });
  229 |   const after = await editor.evaluate((node) => ({
  230 |     top: (node.closest('.cm-scroller') as HTMLElement).scrollTop,
  231 |     text: (node as HTMLElement).textContent?.slice(0, 40) ?? '',
  232 |   }));
  233 |   expect(after.text).toBe(before.text);
  234 |   expect(after.top, `滚动位置从 ${before.top} 掉到 ${after.top}`).toBe(before.top);
  235 |   await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  236 |   expect(await page.evaluate(() => window.getSelection()?.toString() ?? '')).toBe(selected);
  237 | 
  238 |   // 撤销栈还在：一次 Mod-Z 就该回到作者进来之前。
  239 |   await editor.click();
  240 |   await page.keyboard.press(chord('z'));
  241 |   await expect(editor).not.toHaveText(/作者补的一句/);
  242 |   await page.keyboard.press(chord('z'));
  243 |   await expect(editor).not.toHaveText(/作者补的一句/);
  244 | });
  245 | 
  246 | test('模型没配好也不挡人工编辑：能打字、能保存、服务端真的收到', async ({ page, request }) => {
  247 |   // 这一格钉的是"AI 不可用 ≠ 编辑器不可用"：浏览器门的后端从头到尾没有可用 provider
  248 |   // （settings-memory 那条会把它留在离线档），所以这里量的就是作者自己的字。
  249 |   const seeded = await seedAndOpen(page, request, '原文一段', '无模型');
  250 |   await seeded.editor.click();
  251 |   // 两次回车而不是写 `'\n\n'`：这一族字符串在工具链里被换行符转义坑过一次（同一份文件里
  252 |   // 那处 join 也一样），用真实按键序列既没有转义问题，也更接近作者的手。
  253 |   await page.keyboard.press('Enter');
  254 |   await page.keyboard.press('Enter');
  255 |   await page.keyboard.type('作者自己补的第二段。');
  256 |   await expect(page.getByRole('status').filter({ hasText: '未保存' })).toBeVisible();
  257 | 
  258 |   await page.getByRole('button', { name: '保存', exact: true }).click();
  259 |   await expect(page.getByRole('status').filter({ hasText: /已保存/ })).toBeVisible({ timeout: 15_000 });
  260 |   const stored = await serverContent(request, seeded.name);
  261 |   expect(stored).toContain('作者自己补的第二段。');
  262 |   expect(stored).toContain('原文一段');
  263 | });
  264 | 
  265 | test('十万字文档：打开、输入与滚动实测', async ({ page, request }) => {
  266 |   const unit = '一二三四五六七。';
  267 |   const body = Array.from({ length: 25 }, () => unit.repeat(500)).join('\n\n');
  268 |   expect([...body].filter((char) => !/\s/.test(char))).toHaveLength(100_000);
  269 |   const name = await seed(request, body, '十万字');
  270 |   await openWorkspace(page);
  271 |   const row = page.getByRole('treeitem', { name: new RegExp(name) });
  272 |   await expect(row).toBeVisible();
  273 | 
  274 |   // From the click on the row to the status line counting every character: the
  275 |   // read, the store write and CodeMirror's first paint of a 100k buffer.
  276 |   const openedAt = Date.now();
  277 |   const editor = await openNote(page, name);
  278 |   await expect(page.getByRole('status').filter({ hasText: '100000 字' })).toBeVisible();
  279 |   const openMs = Date.now() - openedAt;
  280 | 
  281 |   await editor.click();
  282 |   await page.keyboard.press(chord('ArrowDown'));
  283 | 
  284 |   // 200 real key events into a 100k-character buffer, timed end to end.
  285 |   const typed = 'abcdefghijklmnopqrstuvwxyz'.repeat(7) + '0123456789012345678';
  286 |   const typeStarted = Date.now();
  287 |   await page.keyboard.type(typed, { delay: 0 });
  288 |   const typeMs = Date.now() - typeStarted;
  289 |   const perKey = typeMs / typed.length;
  290 | 
  291 |   await expect(editor).toContainText('0123456789012345678');
  292 |   expect(perKey).toBeLessThanOrEqual(50);
  293 | 
  294 |   const scrollStarted = Date.now();
  295 |   await editor.evaluate((node) => {
  296 |     const scroller = node.closest('.cm-scroller') as HTMLElement;
  297 |     scroller.scrollTop = scroller.scrollHeight / 2;
  298 |   });
  299 |   await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)));
  300 |   const scrollMs = Date.now() - scrollStarted;
  301 | 
  302 |   const previewStarted = Date.now();
  303 |   await page.getByRole('button', { name: '预览', exact: true }).click();
  304 |   await expect(page.getByRole('document', { name: 'Markdown 预览' })).toBeVisible();
  305 |   const previewMs = Date.now() - previewStarted;
  306 |   await page.getByRole('button', { name: '编辑', exact: true }).click();
  307 | 
  308 |   // Reported in the progress record: these are the gate numbers, not estimates.
  309 |   console.log(
  310 |     JSON.stringify({
```