import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * The Agent header keeps Yanxu's original Iconoir SidebarExpand button.
 * It opens the right-hand dock's 开始 page (a peer of the conversation dock's
 * tab strip), and only the 开始 tab is open until the author enters the
 * document workspace. 开始 has one 文稿 entry plus search and the dockable workspace
 * hub; 新建文稿 and 浏览文稿目录 are gone. The left navigation's 文稿 entry and
 * the 开始 page's 文稿 entry both open the original document workspace (header,
 * toolbar, tree, paper and original empty state), never the 开始 page.
 */
test.describe('Agent right workspace control', () => {
  test.use({ viewport: { width: 1600, height: 900 } });

  test.beforeEach(async ({ page, request }) => {
    await ensureExistingStoryWorkspace(request);
    await page.goto('/');
  });

  test('keeps the original SidebarExpand button and opens 开始 with only the 文稿 writing entry', async ({ page }) => {
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await expect(dock).toBeHidden();

    await expect(conversation.getByRole('button', { name: '打开文稿' })).toHaveCount(1);
    await expect(conversation.getByRole('button', { name: /检查器/ })).toHaveCount(0);
    let toggle = conversation.getByRole('button', { name: '打开文稿' });
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    const box = await toggle.boundingBox();
    expect(box!.width).toBeCloseTo(28, 0);
    expect(box!.height).toBeCloseTo(28, 0);

    const glyph = toggle.locator('svg');
    await expect(glyph).toHaveAttribute('viewBox', '0 0 24 24');
    await expect(glyph.locator('path')).toHaveCount(3);
    await expect(glyph.locator('path').nth(1)).toHaveAttribute('d', 'M9.5 21V3');
    await expect(glyph.locator('path').nth(2)).toHaveAttribute('d', 'M5.5 10L7.25 12L5.5 14');
    const glyphBefore = await glyph.innerHTML();
    const closedBg = await toggle.evaluate(el => getComputedStyle(el).backgroundColor);
    const closedColor = await toggle.evaluate(el => getComputedStyle(el).color);

    await toggle.click();
    await expect(dock).toBeVisible();
    toggle = conversation.getByRole('button', { name: '收起文稿' });
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await expect(toggle).toHaveAttribute('aria-controls', 'document-panel');
    expect(await toggle.locator('svg').innerHTML()).toBe(glyphBefore);
    expect(await toggle.evaluate(el => getComputedStyle(el).backgroundColor)).not.toBe(closedBg);
    expect(await toggle.evaluate(el => getComputedStyle(el).color)).not.toBe(closedColor);

    // 开始 is a tab owned by the dock chrome. No manuscript header, toolbar,
    // paper card, or directory sits behind or outside this page.
    const tabs = dock.getByRole('tablist', { name: '已打开文档' });
    await expect(tabs.getByRole('tab', { name: '开始' })).toHaveAttribute('aria-selected', 'true');
    // 默认展开只打开「开始」；「文稿」标签要等作者真的进入文稿工作区才出现。
    await expect(tabs.getByRole('tab', { name: '文稿' })).toHaveCount(0);
    await expect(tabs.getByRole('button', { name: '关闭文稿' })).toHaveCount(0);
    // 左侧「文稿」只在文稿工作区实际可见时选中，开始页不算。
    const navDocuments = page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '文稿', exact: true });
    await expect(navDocuments).toHaveAttribute('aria-pressed', 'false');
    await expect(dock.getByTestId('manuscript-paper')).toHaveCount(0);
    await expect(dock.getByRole('heading', { name: '文稿', exact: true })).toHaveCount(0);
    await expect(dock.getByRole('group', { name: '文稿操作' })).toHaveCount(0);
    await expect(dock.getByTestId('dock-tree')).toHaveCount(0);

    const guide = dock.getByRole('region', { name: '开始' });
    await expect(guide.getByRole('heading', { name: '从这里开始写作' })).toBeVisible();
    const cards = guide.getByRole('list', { name: '写作者入口' });
    await expect(cards.getByRole('listitem')).toHaveCount(2);
    expect(await cards.evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(2);
    await expect(cards.getByRole('button', { name: '文稿', exact: true })).toBeVisible();
    await expect(cards.getByRole('button', { name: /搜索与跳转/ })).toBeVisible();
    await expect(cards.getByRole('button', { name: /新建文稿/ })).toHaveCount(0);
    await expect(cards.getByRole('button', { name: /浏览文稿目录/ })).toHaveCount(0);
    await expect(cards.getByRole('listitem').first().locator('svg')).toBeVisible();
    const hub = guide.getByRole('navigation', { name: '在右侧打开' });
    await expect(hub.getByRole('button')).toHaveCount(7);
    for (const name of ['故事资料', '故事线', '图谱', '蓝图', '交付', '智能体', '推演剧场']) {
      await expect(hub.getByRole('button', { name, exact: true })).toBeVisible();
    }

    const guideBox = await guide.boundingBox();
    const dockBox = await dock.boundingBox();
    expect(guideBox!.width).toBeGreaterThan(0);
    expect(guideBox!.height).toBeGreaterThan(300);
    expect(guideBox!.y).toBeGreaterThanOrEqual(dockBox!.y);
    expect(guideBox!.y + guideBox!.height).toBeLessThanOrEqual(dockBox!.y + dockBox!.height + 1);

    // Dock-level controls belong to the strip, present on 开始 as well.
    await expect(dock.getByRole('button', { name: '收起文稿工作区' })).toBeVisible();
    await expect(dock.getByRole('button', { name: '放大', exact: true })).toBeVisible();
    await expect(dock.getByRole('button', { name: '文稿栏停靠方向' })).toBeVisible();

    // Capture the real post-build result for visual review.
    await page.screenshot({ path: test.info().outputPath('right-workspace-dock-start.png'), fullPage: true });

    // The 文稿 entry opens the original document workspace, not another start/directory page.
    await cards.getByRole('button', { name: '文稿', exact: true }).click();
    await expect(dock.getByTestId('document-start-guide')).toHaveCount(0);
    await expect(dock.getByRole('heading', { name: '文稿', exact: true })).toHaveCount(0);
    await expect(dock.getByTestId('manuscript-paper')).toBeVisible();
    await expect(dock.getByTestId('dock-tree')).toBeVisible();
    await expect(dock.getByRole('heading', { name: '从一份文稿开始' })).toBeVisible();
    await expect(dock.getByRole('tab', { name: '开始' })).toHaveAttribute('aria-selected', 'false');
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(dock.getByRole('button', { name: '关闭文稿' })).toBeVisible();
    await expect(navDocuments).toHaveAttribute('aria-pressed', 'true');

    const conversationBox = await conversation.boundingBox();
    const dockBox2 = await dock.boundingBox();
    expect(conversationBox!.x + conversationBox!.width).toBeLessThanOrEqual(dockBox2!.x + 2);
    await toggle.click();
    await expect(dock).toBeHidden();
    toggle = conversation.getByRole('button', { name: '打开文稿' });
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await expect(navDocuments).toHaveAttribute('aria-pressed', 'false');

    // Reopening from the right header returns to 开始, not the original workspace.
    await toggle.click();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(dock.getByTestId('manuscript-paper')).toHaveCount(0);
    await expect(navDocuments).toHaveAttribute('aria-pressed', 'false');
  });

  test('left navigation 文稿 opens the original document workspace, not 开始', async ({ page }) => {
    const nav = page.getByRole('navigation', { name: '项目内容' });
    await nav.getByRole('button', { name: '文稿', exact: true }).click();
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await expect(dock).toBeVisible();
    // The left navigation restores the previous full-screen original workspace.
    await expect(conversation).toBeHidden();
    await expect(page.getByRole('separator', { name: '调整文稿工作区宽度' })).toHaveCount(0);
    await expect(dock.getByTestId('document-start-guide')).toHaveCount(0);
    await expect(dock.getByRole('tab', { name: '开始' })).toHaveCount(0);
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(nav.getByRole('button', { name: '文稿', exact: true })).toHaveAttribute('aria-pressed', 'true');
    await expect(dock.getByRole('heading', { name: '文稿', exact: true })).toHaveCount(0);
    await expect(dock.getByTestId('manuscript-paper')).toBeVisible();
    await expect(dock.getByTestId('dock-tree')).toBeVisible();
    await expect(dock.getByRole('heading', { name: '从一份文稿开始' })).toBeVisible();
    await dock.getByRole('button', { name: '关闭文稿' }).click();
    // 关闭的是「文稿」标签，不是整个右侧 Dock：留在开始页，标签消失。
    await expect(dock).toBeVisible();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveCount(0);
    await expect(dock.getByRole('tab', { name: '开始' })).toHaveAttribute('aria-selected', 'true');
    await dock.getByRole('button', { name: '收起文稿工作区' }).click();
    await expect(dock).toBeHidden();
  });

  test('closing the 文稿 tab removes only the tab and keeps the right dock open', async ({ page }) => {
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await dock.getByRole('region', { name: '开始' }).waitFor();
    await dock.getByRole('button', { name: '文稿', exact: true }).click();
    await dock.getByRole('heading', { name: '从一份文稿开始' }).waitFor();
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveAttribute('aria-selected', 'true');

    await dock.getByRole('button', { name: '关闭文稿' }).click();
    await expect(dock).toBeVisible();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveCount(0);
    await expect(dock.getByRole('tab', { name: '开始' })).toHaveAttribute('aria-selected', 'true');

    // Reopening the dock from the header must not resurrect the closed 文稿 tab.
    await conversation.getByRole('button', { name: '收起文稿' }).click();
    await expect(dock).toBeHidden();
    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(dock.getByRole('tab', { name: '文稿', exact: true })).toHaveCount(0);
  });

  test('aligns the right dock top bar with the agent conversation tab bar when docked sections are open', async ({ page }) => {
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await dock.getByRole('region', { name: '开始' }).waitFor();
    // 先打开文稿工作区，让「文稿」标签与「开始」标签并存，再停靠一个分区页面。
    await dock.getByRole('button', { name: '文稿', exact: true }).click();
    await dock.getByRole('heading', { name: '从一份文稿开始' }).waitFor();
    await dock.getByRole('tab', { name: '开始' }).click();
    await dock.getByRole('region', { name: '开始' }).waitFor();
    await dock.getByRole('navigation', { name: '在右侧打开' }).getByRole('button', { name: '故事资料' }).click();
    await page.getByRole('tab', { name: '故事资料' }).waitFor();
    await page.getByRole('tab', { name: '文稿' }).click();

    const conversationBar = conversation.locator('header').first();
    const dockBar = dock.getByTestId('document-dock-chrome');
    const conversationBox = await conversationBar.boundingBox();
    const dockBox = await dockBar.boundingBox();
    expect(conversationBox).not.toBeNull();
    expect(dockBox).not.toBeNull();
    expect(dockBox!.y).toBeCloseTo(conversationBox!.y, 0);
    expect(dockBox!.height).toBeCloseTo(conversationBox!.height, 0);
    expect(dockBox!.height).toBe(40);
    // The docked section tabs and document tabs share this one top bar.
    await expect(dock.getByRole('tab', { name: '故事资料' })).toBeVisible();
    await expect(dock.getByRole('tab', { name: '文稿' })).toBeVisible();
    await expect(page.locator('[aria-label="右侧坞页面"]')).toHaveCount(0);
  });

  test('docks opening, switching and closing documents as tabs in the same right-hand dock', async ({ page, request }) => {
    const config = await (await request.get('/api/config')).json();
    const project = config.story.projectId;
    const stamp = Date.now().toString(36);
    const firstName = `停靠验收甲-${stamp}`;
    const secondName = `停靠验收乙-${stamp}`;
    for (const name of [firstName, secondName]) {
      const saved = await request.post(`/api/notes/${encodeURIComponent(`${name}.md`)}?project_id=${project}`, {
        data: { content: `# ${name}\n\n这是${name}的正文。\n`, if_absent: true, operation_id: `right-dock-${name}` },
      });
      expect(saved.ok()).toBe(true);
    }

    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await expect(dock.getByRole('tab', { name: '文稿' })).toHaveCount(0);
    await dock.getByRole('button', { name: '文稿', exact: true }).click();
    const tree = dock.getByRole('tree', { name: '项目文件' });
    await expect(tree).toBeVisible();
    const row = (name: string) => dock.locator(`[role="treeitem"][data-path="${name}.md"]`);
    await row(firstName).click();
    await expect(dock.getByRole('textbox', { name: '文档正文' })).toContainText(`这是${firstName}的正文。`);
    await expect(dock.getByTestId('manuscript-paper')).toBeVisible();

    const tabs = dock.getByRole('tablist', { name: '已打开文档' });
    await expect(tabs.getByRole('tab')).toHaveCount(3);
    await expect(tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(tabs.getByRole('tab', { name: '开始' })).toHaveAttribute('aria-selected', 'false');
    await expect(tabs.getByRole('tab', { name: '文稿', exact: true })).toHaveAttribute('aria-selected', 'false');

    // Opening a document keeps the start page available as a tab.
    await tabs.getByRole('tab', { name: '开始' }).click();
    await expect(dock.getByRole('region', { name: '开始' })).toBeVisible();
    await expect(tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true })).toBeVisible();
    await tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true }).click();
    await expect(dock.getByRole('textbox', { name: '文档正文' })).toContainText(`这是${firstName}的正文。`);

    await row(secondName).click();
    await expect(tabs.getByRole('tab', { name: `${secondName}（${secondName}.md）`, exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true })).toHaveAttribute('aria-selected', 'false');
    await expect(dock.getByRole('textbox', { name: '文档正文' })).toContainText(`这是${secondName}的正文。`);

    await tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true }).click();
    await expect(dock.getByRole('textbox', { name: '文档正文' })).toContainText(`这是${firstName}的正文。`);
    await expect(tabs.getByRole('tab', { name: `${firstName}（${firstName}.md）`, exact: true })).toHaveAttribute('aria-selected', 'true');
    await dock.getByRole('button', { name: `关闭 ${secondName}.md` }).click();
    await expect(tabs.getByRole('tab', { name: `${secondName}（${secondName}.md）`, exact: true })).toHaveCount(0);
    await dock.getByRole('button', { name: `关闭 ${firstName}.md` }).click();
    // This dock was opened as the original document workspace, so closing the last
    // document returns to its original empty state, not the 开始 page.
    await expect(dock.getByRole('heading', { name: '从一份文稿开始' })).toBeVisible();
    await expect(dock.getByTestId('manuscript-paper')).toBeVisible();
    await expect(dock.getByTestId('document-start-guide')).toHaveCount(0);
    await expect(tabs.getByRole('tab')).toHaveCount(2);
    await expect(tabs.getByRole('tab', { name: '文稿', exact: true })).toHaveAttribute('aria-selected', 'true');
  });

  test('replaces an open More-menu inspector instead of stacking two right columns', async ({ page }) => {
    const conversation = page.getByRole('region', { name: '当前任务对话' });
    const dock = page.getByRole('region', { name: '文稿工作区' });
    await conversation.getByRole('button', { name: '更多' }).click();
    await page.getByRole('menuitem', { name: '项目故事记忆' }).click();
    const inspector = page.getByTestId('agent-inspector-rail');
    await expect(inspector).toBeVisible();
    await expect(dock).toBeHidden();
    await expect(inspector.getByRole('button', { name: '文稿' })).toHaveCount(0);
    await expect(inspector.getByRole('button', { name: '检查器' })).toHaveCount(0);

    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await expect(dock).toBeVisible();
    await expect(inspector).toBeHidden();
    await conversation.getByRole('button', { name: '收起文稿' }).click();
    await expect(dock).toBeHidden();
    await expect(inspector).toBeHidden();

    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await expect(dock).toBeVisible();
    await conversation.getByRole('button', { name: '更多' }).click();
    await page.getByRole('menuitem', { name: '项目故事记忆' }).click();
    await expect(inspector).toBeVisible();
    await expect(dock).toBeHidden();
    await conversation.getByRole('button', { name: '打开文稿' }).click();
    await expect(dock).toBeVisible();
    await expect(inspector).toBeHidden();
  });
});
