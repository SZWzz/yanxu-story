# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: authoring-enhancements.spec.ts >> light 749: 专注、排版偏好与快开查阅返回保留写作上下文
- Location: browser-tests/authoring-enhancements.spec.ts:11:3

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: true
Received: false
```

# Page snapshot

```yaml
- generic [ref=e3]:
  - complementary "项目与创作任务" [ref=e5]:
    - button "切换项目" [ref=e6]:
      - generic [aria-hidden] [ref=e7]: 工
    - button "展开任务侧栏" [ref=e8]
    - button "新建对话" [ref=e12]
    - button "搜索与跳转" [ref=e15]
    - button "首页" [ref=e20]
    - navigation "项目内容" [ref=e25]:
      - button "文稿" [pressed] [ref=e26]
      - button "故事资料" [ref=e30]
      - button "图谱" [ref=e35]
      - button "蓝图" [ref=e39]
      - button "交付" [ref=e43]
    - button "设置" [ref=e47]
  - region "文稿工作区" [ref=e54]:
    - generic [ref=e55]:
      - button "展开草稿树" [pressed] [ref=e56]
      - heading "文稿" [level=2] [ref=e60]
      - group "文稿操作" [ref=e61]:
        - generic [ref=e62]:
          - button "预览" [ref=e63]
          - button "保存" [ref=e68] [cursor=pointer]
        - group "文稿布局" [ref=e70]:
          - generic "返回任务，保留当前文稿" [ref=e71]:
            - button "返回任务" [pressed] [ref=e72]
          - group [ref=e75]:
            - button "文稿更多选项" [ref=e76] [cursor=pointer]
            - option "标准 · 16"
            - option "较大 · 18" [selected]
            - option "大号 · 20"
            - option "紧凑"
            - option "舒展"
            - option "宽松" [selected]
            - option "窄" [selected]
            - option "标准"
            - option "宽"
          - generic "收起文稿，保留草稿" [ref=e81]:
            - button "收起文稿工作区" [ref=e82] [cursor=pointer]
    - list "已打开文档" [ref=e83]:
      - listitem [ref=e84]:
        - generic [ref=e85]:
          - button "第二十一章 灯塔（章节/21.md）" [pressed] [ref=e86] [cursor=pointer]:
            - generic "章节/21.md" [ref=e87]: 第二十一章 灯塔
          - button "关闭 章节/21.md" [ref=e88] [cursor=pointer]: ×
    - generic [ref=e90]:
      - generic [ref=e92]:
        - heading "第二十一章 灯塔" [level=3] [ref=e93]
        - paragraph [ref=e94]: 章节/21.md
      - textbox "文档正文" [active] [ref=e99]:
        - generic [ref=e101]: 第80段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e103]: 第81段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e105]: 第82段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e107]: 第83段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e109]: 第84段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e111]: 第85段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e113]: 第86段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e115]: 第87段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e117]: 第88段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e119]: 第89段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e121]: 第90段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e123]: 第91段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e125]: 第92段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e127]: 第93段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e129]: 第94段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。
        - generic [ref=e132]: 第120段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。保留续写片段
      - status [ref=e133]:
        - generic [ref=e134]: 已保存 17:31:17
        - generic [ref=e135]: ·
        - generic [ref=e136]: 4448 词 / 5181 字
        - generic [ref=e137]: · 选中 6 字
```

# Test source

```ts
  1  | import { expect, test, type Locator } from '@playwright/test';
  2  | import { selectAndSwitchProject } from './project-switcher';
  3  | 
  4  | const mod = process.platform === 'darwin' ? 'Meta' : 'Control';
  5  | const selectedText = (editor: Locator) => editor.evaluate(node => {
  6  |   const selection = window.getSelection();
  7  |   return selection?.anchorNode && node.contains(selection.anchorNode) ? selection.toString() : '';
  8  | });
  9  | 
  10 | for (const theme of ['light', 'dark'] as const) for (const width of [1440, 749, 390]) {
  11 |   test(`${theme} ${width}: 专注、排版偏好与快开查阅返回保留写作上下文`, async ({ page, request }, info) => {
  12 |     test.setTimeout(60000);
  13 |     const stamp = `${theme}-${width}-${Date.now()}`;
  14 |     const project = `authoring-${stamp}`;
  15 |     const name = `工作流-${stamp}`;
  16 |     expect((await request.post('/api/story/projects', { data: { project_id: project, name } })).ok()).toBe(true);
  17 |     const titles = ['第二十章 归航', '第二十一章 灯塔'];
  18 |     for (let i = 0; i < 2; i++) expect((await request.post(`/api/story/chapters?project_id=${project}`, { data: {
  19 |       title: titles[i], note_path: `章节/${20 + i}.md`, status: 'drafting',
  20 |       content: i === 0 ? '旧船终于归航。' : '# 灯塔\n\n' + Array.from({ length: 120 }, (_, n) => `第${n + 1}段，顾宁沿着潮线寻找旧日留下的回信。灯塔仍然亮着，她决定把未写完的故事继续下去。`).join('\n\n'),
  21 |     } })).ok()).toBe(true);
  22 |     const entityResponse = await request.post(`/api/story/entities?project_id=${project}`, { data: { kind: 'character', name: '守灯人顾宁', summary: '在灯塔等候回信的人。' } });
  23 |     expect(entityResponse.ok()).toBe(true);
  24 |     await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
  25 |     await page.emulateMedia({ reducedMotion: 'reduce' });
  26 |     await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
  27 |     await page.goto('/');
  28 |     await page.getByRole('button', { name: '切换项目', exact: true }).click();
  29 |     await selectAndSwitchProject(page, name);
  30 |     await page.getByRole('button', { name: `继续写作：${titles[1]}`, exact: true }).click();
  31 |     const dock = page.getByRole('region', { name: '文稿工作区' });
  32 |     const editor = dock.getByRole('textbox', { name: '文档正文' });
  33 |     await expect(editor).toContainText('灯塔');
  34 |     const editorNode = await dock.locator('.cm-editor').elementHandle();
  35 |     const more = dock.getByRole('button', { name: '文稿更多选项' });
  36 |     await more.click();
  37 |     await dock.getByRole('combobox', { name: '字号', exact: true }).selectOption('18');
  38 |     await dock.getByRole('combobox', { name: '行距', exact: true }).selectOption('2.2');
  39 |     await dock.getByRole('combobox', { name: '正文宽度', exact: true }).selectOption('640');
  40 |     await more.press('Escape');
  41 |     const typography = () => dock.locator('.cm-scroller').evaluate(node => ({ size: getComputedStyle(node).fontSize, line: parseFloat(getComputedStyle(node).lineHeight) }));
  42 |     await expect.poll(typography).toEqual({ size: '18px', line: 39.6 });
  43 |     expect(await editor.evaluate(node => node.getBoundingClientRect().width)).toBeLessThanOrEqual(640);
  44 |     await editor.click();
  45 |     await page.keyboard.press(`${mod}+End`);
  46 |     await page.keyboard.insertText('保留续写片段');
  47 |     for (let i = 0; i < 6; i++) await page.keyboard.press('Shift+ArrowLeft');
  48 |     const selection = await selectedText(editor);
  49 |     expect(selection.length).toBeGreaterThan(0);
  50 |     await more.click();
  51 |     await dock.getByRole('button', { name: '专注写作', exact: true }).click();
  52 |     await expect(dock).toHaveAttribute('data-focus-mode', 'true');
  53 |     await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toHaveCount(0);
  54 |     expect(await dock.locator('.cm-editor').evaluate((node, original) => node === original, editorNode)).toBe(true);
  55 |     await expect.poll(() => selectedText(editor)).toBe(selection);
  56 |     await page.mouse.move(2, 2);
  57 |     await page.screenshot({ path: info.outputPath(`focus-${theme}-${width}.png`), animations: 'disabled' });
  58 |     await editor.press('Escape');
  59 |     await expect(dock).toHaveAttribute('data-focus-mode', 'false');
  60 |     await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toBeVisible();
  61 |     await page.keyboard.press(`${mod}+k`);
  62 |     const search = page.getByRole('dialog', { name: '搜索与跳转' });
  63 |     const input = search.getByRole('combobox', { name: '搜索当前项目' });
  64 |     await input.fill('顾宁');
  65 |     const material = search.getByRole('option', { name: /守灯人顾宁/ });
  66 |     await expect(material).toBeVisible();
  67 |     await page.mouse.move(2, 2);
  68 |     await page.screenshot({ path: info.outputPath(`quick-open-${theme}-${width}.png`), animations: 'disabled' });
  69 |     await material.click();
  70 |     await expect(page.getByTestId('story-entity-detail')).toContainText('在灯塔等候回信的人。');
  71 |     await page.getByRole('button', { name: '返回写作文稿', exact: true }).click();
  72 |     await expect(dock.getByRole('heading', { name: titles[1], exact: true })).toBeVisible();
  73 |     await expect(editor).toContainText('保留续写片段');
> 74 |     expect(await dock.locator('.cm-editor').evaluate((node, original) => node === original, editorNode)).toBe(true);
     |                                                                                                          ^ Error: expect(received).toBe(expected) // Object.is equality
  75 |     await expect.poll(() => selectedText(editor)).toBe(selection);
  76 |     await editor.press(`${mod}+z`);
  77 |     await expect(editor).not.toContainText('保留续写片段');
  78 |     await page.keyboard.press(`${mod}+k`);
  79 |     await search.getByRole('combobox', { name: '搜索当前项目' }).fill('归航');
  80 |     await search.getByRole('option', { name: /第二十章 归航/ }).click();
  81 |     await expect(editor).toContainText('旧船终于归航。');
  82 |     await dock.getByRole('button', { name: '返回写作文稿', exact: true }).click();
  83 |     await expect(editor).toContainText('第120段');
  84 |     expect(await page.evaluate(() => JSON.parse(localStorage.getItem('storyide.writing-preferences.v1') ?? 'null'))).toEqual({ fontSize: 18, lineHeight: 2.2, width: 640 });
  85 |     await page.reload();
  86 |     await page.keyboard.press(`${mod}+k`);
  87 |     await search.getByRole('combobox', { name: '搜索当前项目' }).fill('灯塔');
  88 |     await search.getByRole('option', { name: /第二十一章 灯塔/ }).click();
  89 |     await expect.poll(typography).toEqual({ size: '18px', line: 39.6 });
  90 |     await expect(editor).toContainText('第120段');
  91 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  92 |   });
  93 | }
  94 | 
```