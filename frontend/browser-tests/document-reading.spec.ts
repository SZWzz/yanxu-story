import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';
const mod = process.platform === 'darwin' ? 'Meta' : 'Control';

for (const theme of ['light', 'dark'] as const) for (const width of [1440, 749, 390]) {
  test(`${theme} ${width}: manuscript reading, display options and chapter tabs`, async ({ page, request }, info) => {
    const project = `manuscript-${theme}-${width}-${Date.now()}`;
    const name = `文稿阅读-${theme}-${width}`;
    expect((await request.post('/api/story/projects', { data: { project_id: project, name } })).ok()).toBe(true);
    const titles = ['第二十章 旧船与回信', '第二十一章 潮线闭合之前'];
    for (let i = 0; i < 2; i += 1) expect((await request.post(`/api/story/chapters?project_id=${project}`, { data: {
      title: titles[i], note_path: `章节/卷二/${20 + i}.md`, status: 'drafting',
      content: i === 0 ? '她在旧船的舷窗边读完回信。' : '# 潮线闭合之前\n\n' + '潮声越过甲板，守灯人把未完成的手稿摊在桌上。远处的灯依次熄灭，他知道这一夜必须作出选择。\n\n'.repeat(50),
    } })).ok()).toBe(true);
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.goto('/');
    await page.getByRole('button', { name: '切换项目', exact: true }).click();
    await selectAndSwitchProject(page, name);
    await page.getByRole('button', { name: `继续写作：${titles[1]}`, exact: true }).click();
    const dock = page.getByRole('region', { name: '文稿工作区' });
    const editor = dock.getByRole('textbox', { name: '文档正文' });
    await expect(editor).toBeVisible();
    await expect(dock.getByRole('heading', { name: titles[1], exact: true })).toBeVisible();
    const actions = dock.getByRole('group', { name: '文稿操作', exact: true });
    await expect(actions).toBeVisible();
    const controls = [actions.getByRole('button', { name: '预览', exact: true }), actions.getByRole('button', { name: '保存', exact: true }), actions.getByRole('button', { name: '文稿更多选项', exact: true })];
    // Maximize and collapse now belong to the dock's own tab-strip chrome, not the manuscript toolbar.
    const dockChrome = dock.getByTestId('document-dock-chrome');
    await expect(dockChrome.getByRole('button', { name: '返回任务', exact: true })).toBeVisible();
    await expect(dockChrome.getByRole('button', { name: '收起文稿工作区', exact: true })).toBeVisible();
    const boxes = await Promise.all(controls.map(control => control.boundingBox()));
    expect(boxes.every(box => box !== null)).toBe(true);
    expect(Math.max(...boxes.map(box => box!.y)) - Math.min(...boxes.map(box => box!.y))).toBeLessThanOrEqual(1);
    for (const box of boxes) {
      expect(box!.height).toBe(width === 390 ? 44 : 32);
      if (width === 390) expect(box!.width).toBeGreaterThanOrEqual(44);
    }
    expect(await controls[0].evaluate(node => getComputedStyle(node).fontSize)).toBe('13px');
    await expect(page.getByRole('heading', { name: '今天，想把故事推进到哪一步？' })).toHaveCount(0);
    await expect(dock.getByText('未选中', { exact: true })).toHaveCount(0);
    await expect(dock.locator('.cm-lineNumbers')).toHaveCount(0);
    const typography = await dock.locator('.cm-scroller').evaluate(node => ({ family: getComputedStyle(node).fontFamily, size: getComputedStyle(node).fontSize, line: getComputedStyle(node).lineHeight }));
    expect(typography.size).toBe('16px');
    expect(typography.family).not.toContain('JetBrains');
    expect(parseFloat(typography.line)).toBeGreaterThanOrEqual(29);
    const geometry = await editor.evaluate(node => ({ width: node.getBoundingClientRect().width, padding: parseFloat(getComputedStyle(node).paddingLeft) }));
    expect(geometry.width).toBeLessThanOrEqual(768);
    expect(geometry.padding).toBeGreaterThanOrEqual(16);
    if (width === 1440) expect(geometry.width).toBeGreaterThanOrEqual(640);
    if (width < 800) {
      await expect(dock.getByTestId('dock-tree')).toHaveCount(0);
      expect(geometry.width).toBeGreaterThan(width === 390 ? 240 : 500);
    }
    const view = await dock.locator('.cm-editor').elementHandle();
    await editor.click();
    await page.keyboard.press(`${mod}+End`);
    await page.keyboard.insertText('独立保留的结尾');
    const options = dock.getByRole('button', { name: '文稿更多选项', exact: true });
    await options.click();
    await dock.getByRole('button', { name: '显示行号', exact: true }).click();
    await expect(dock.locator('.cm-lineNumbers')).toBeVisible();
    expect(await dock.locator('.cm-editor').evaluate((node, original) => node === original, view)).toBe(true);
    await dock.getByRole('button', { name: '显示行号', exact: true }).click();
    await options.press('Escape');
    await expect(options).toBeFocused();
    await editor.click();
    await page.keyboard.press(`${mod}+z`);
    await expect(editor).not.toContainText('独立保留的结尾');
    await dock.getByRole('button', { name: '预览', exact: true }).click();
    await expect(dock.locator('.markdown-preview')).toContainText('守灯人');
    await dock.getByRole('button', { name: '编辑', exact: true }).click();
    await expect(editor).toContainText('守灯人');
    // Directory opens without covering the toolbar; choosing a chapter uses the existing owner.
    const expand = dock.getByRole('button', { name: '展开草稿树', exact: true });
    if (await expand.isVisible()) await expand.click();
    const tree = dock.getByRole('tree', { name: '项目文件' });
    await expect(tree).toBeVisible();
    const folder = tree.getByRole('treeitem', { name: /^章节 / });
    if (await folder.getAttribute('aria-expanded') === 'false') await folder.click();
    const volume = tree.getByRole('treeitem', { name: /^卷二 / });
    if (await volume.getAttribute('aria-expanded') === 'false') await volume.click();
    await tree.getByRole('treeitem', { name: /^20(?:\s|$)/ }).click();
    await expect(dock.getByRole('heading', { name: titles[0], exact: true })).toBeVisible();
    await expect(editor).toContainText('她在旧船的舷窗边读完回信。');
    const tabs = dock.getByRole('tablist', { name: '已打开文档' });
    await expect(tabs.getByRole('tab', { name: `${titles[1]}（章节/卷二/21.md）`, exact: true })).toContainText(titles[1]);
    await tabs.getByRole('tab', { name: `${titles[1]}（章节/卷二/21.md）`, exact: true }).click();
    await expect(tabs.getByRole('tab', { name: `${titles[1]}（章节/卷二/21.md）`, exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(dock.getByRole('heading', { name: titles[1], exact: true })).toBeVisible();
    await expect(editor).toContainText('守灯人');
    if (width === 1440) await dock.getByRole('button', { name: '收起草稿树', exact: true }).click();
    await editor.evaluate(node => node.closest('.cm-scroller')!.scrollTop = 0);
    await page.mouse.move(2, 2);
    await page.screenshot({ path: info.outputPath(`manuscript-${theme}-${width}.png`), animations: 'disabled' });
    await options.click();
    await page.mouse.move(2, 2);
    await page.screenshot({ path: info.outputPath(`manuscript-options-${theme}-${width}.png`), animations: 'disabled' });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}
