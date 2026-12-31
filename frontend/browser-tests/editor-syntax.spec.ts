/**
 * Figma 附录 B · 014「文稿编辑器 · 语法主题记号表」。
 *
 * 设计的一条规则：**标记一律后退，正文是唯一的主角**；accent 只给链接与当前行的行号标。
 * 这条用例逐个记号量 —— 因为"看起来淡一点"不是判据，而 CodeMirror 的默认高亮
 * （`defaultHighlightStyle`）恰好把标记和正文画成同一个层级。
 */

import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

const DOC = [
  '# 第一章 序章',
  '',
  '正文里有一处**加粗**与一段 `行内代码`，还有一个[链接](https://example.com/v)。',
  '',
  '> 引用正文比正文淡一档。',
  '',
  '- 列表里的标记不许用 accent',
  '',
  '<!-- storyide:chapter -->',
  '',
  '最后一行的正文。',
].join('\n');

test('语法主题记号：标记退淡、正文唯一主角、accent 只给链接与当前行号', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const stamp = Date.now();
  const path = `语法记号-${stamp}.md`;
  const seeded = await request.post(`/api/notes/${encodeURIComponent(path)}?project_id=${project}`, {
    data: { content: DOC, if_absent: true, operation_id: `syntax-${stamp}` },
  });
  expect(seeded.status()).toBe(200);

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click();
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await page.getByRole('treeitem', { name: path.replace(/\.md$/, '') }).click();
  const content = page.locator('.cm-content');
  await expect(content).toBeVisible();
  await expect(content).toContainText('第一章 序章');

  // 参照色：拿同一批 token 现算一遍，避免把 oklch 字面量抄进用例。
  const reference = await page.evaluate(() => {
    const read = (token: string) => {
      const probe = document.createElement('span');
      probe.style.color = `var(${token})`;
      document.body.appendChild(probe);
      const color = getComputedStyle(probe).color;
      probe.remove();
      return color;
    };
    const background = (token: string) => {
      const probe = document.createElement('span');
      probe.style.backgroundColor = `var(${token})`;
      document.body.appendChild(probe);
      const color = getComputedStyle(probe).backgroundColor;
      probe.remove();
      return color;
    };
    return {
      ink: read('--color-ink'),
      ink3: read('--color-ink-3'),
      accentInk: read('--color-accent-ink'),
      inset: background('--color-inset'),
    };
  });

  /** 找到包含这段文字的那个 span，读它的计算样式。 */
  const styleOf = (needle: string) =>
    page.evaluate((text) => {
      const walker = document.createTreeWalker(document.querySelector('.cm-content') as Node, NodeFilter.SHOW_TEXT);
      let node: Node | null;
      while ((node = walker.nextNode())) {
        if (node.textContent && node.textContent.includes(text)) {
          const el = node.parentElement as HTMLElement;
          const style = getComputedStyle(el);
          return {
            color: style.color,
            background: style.backgroundColor,
            weight: style.fontWeight,
            decoration: style.textDecorationLine,
            text: node.textContent,
          };
        }
      }
      return null;
    }, needle);

  const heading = await styleOf('第一章 序章');
  expect(heading, '找不到标题正文').not.toBeNull();
  // 标题只加粗，不换色（保住 28px 行网格，也不跟正文抢层级）。
  expect(heading!.weight).toBe('600');
  expect(heading!.color).toBe(reference.ink);

  const headingMark = await styleOf('#');
  expect(headingMark, '找不到标题标记').not.toBeNull();
  expect(headingMark!.color, '标题标记没有退到最淡').toBe(reference.ink3);

  const strong = await styleOf('加粗');
  expect(strong!.weight, '强调内容没有加粗').toBe('600');
  const strongMark = await styleOf('**');
  expect(strongMark!.color, '`**` 标记没有退淡').toBe(reference.ink3);

  const link = await styleOf('链接');
  expect(link!.color, '链接不是 accent').toBe(reference.accentInk);
  expect(link!.decoration).toContain('underline');

  const code = await styleOf('行内代码');
  expect(code!.background, '行内代码没有 inset 底').toBe(reference.inset);

  const listMark = await styleOf('-');
  expect(listMark!.color, '列表标记用了强调色（设计里 accent 只给链接与当前行）').toBe(reference.ink3);

  const machine = await styleOf('<!--');
  expect(machine!.color, '机器标记没有退到最淡').toBe(reference.ink3);

  // Line numbers are an explicit writing preference, off by default.
  await page.getByRole('button', { name: '文稿更多选项', exact: true }).click();
  const lineNumbers = page.getByRole('button', { name: '显示行号', exact: true });
  if (await lineNumbers.getAttribute('aria-pressed') !== 'true') await lineNumbers.click();
  await page.keyboard.press('Escape');
  await content.click();
  // 当前行行号：提亮 + 加粗 + 左侧 2px accent 标。
  const gutter = await page.evaluate(() => {
    const active = document.querySelector('.cm-activeLineGutter') as HTMLElement | null;
    if (!active) return null;
    const style = getComputedStyle(active);
    return { weight: style.fontWeight, shadow: style.boxShadow, color: style.color };
  });
  expect(gutter, '找不到当前行行号').not.toBeNull();
  expect(gutter!.weight).toBe('600');
  expect(gutter!.shadow).toContain('inset');
  expect(gutter!.color).toBe(reference.ink);
});
