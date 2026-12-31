import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';
import { measureContrast } from './contrast';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

test('写作查资料保留正文，本章关联与最近查看可返回，编辑选择保留草稿保护', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const stamp = Date.now().toString();
  const name = `写作人物${stamp}`;
  const chapterName = `写作章节${stamp}`;
  const entityResponse = await request.post(`/api/story/entities?project_id=${project}`, { data: { kind: 'character', name, summary: '守灯人' } });
  expect(entityResponse.status()).toBe(200);
  const entity = await entityResponse.json();
  const profile = await request.patch(`/api/story/entities/${entity.id}/profile?project_id=${project}`, { data: {
    expected_revision_id: entity.revision_id, profile: { personality: '克制', goals: '找到旧港' },
  } });
  expect(profile.status()).toBe(200);
  const chapterResponse = await request.post(`/api/story/chapters?project_id=${project}`, { data: {
    title: chapterName, note_path: `${chapterName}.md`, content: '正文原文', operation_id: `chapter-material-${stamp}`,
  } });
  expect(chapterResponse.status()).toBe(200);
  const chapter = await chapterResponse.json();
  const thread = await request.post(`/api/story/threads?project_id=${project}`, { data: {
    title: `关联故事线${stamp}`, entity_ids: [entity.id], chapter_ids: [chapter.id],
  } });
  expect(thread.status(), await thread.text()).toBe(200);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '文稿', exact: true }).click();
  await page.getByRole('tree', { name: '项目文件' }).getByRole('treeitem', { name: `${chapterName} ${chapterName} 的操作菜单`, exact: true }).click();
  const editor = page.getByRole('textbox', { name: '文档正文' });
  await expect(editor).toHaveText('正文原文');
  await editor.fill('写作中的正文仍在');
  await openStoryPanel(page);
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  await expect(editor).toHaveText('写作中的正文仍在');
  const quickAccess = page.getByRole('region', { name: '快速查阅', exact: true });
  await quickAccess.getByRole('button', { name: '本章资料', exact: true }).click();
  await quickAccess.getByRole('button', { name: `本章资料 ${name}`, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail.getByRole('heading', { name, exact: true })).toBeVisible();
  await detail.getByRole('button', { name: '编辑资料', exact: true }).click();
  await detail.getByRole('textbox', { name: '简介', exact: true }).fill('尚未保存的简介');
  // Header edit selection remains available while editing, and must use the same coordinator.
  await detail.getByRole('button', { name: '选择编辑内容', exact: true }).click();
  await page.getByRole('option', { name: '详细设定', exact: true }).click();
  const leave = page.getByRole('alertdialog', { name: /未保存/ });
  await expect(leave).toBeVisible();
  await leave.getByRole('button', { name: '取消', exact: true }).click();
  await expect(detail.getByRole('textbox', { name: '简介', exact: true })).toHaveValue('尚未保存的简介');
  await detail.getByRole('button', { name: '取消编辑', exact: true }).click();
  await page.getByRole('button', { name: '返回资料库', exact: true }).click();
  await quickAccess.getByRole('button', { name: '最近查看', exact: true }).click();
  await quickAccess.getByRole('button', { name: `最近查看 ${name}`, exact: true }).click();
  await expect(detail.getByRole('heading', { name, exact: true })).toBeVisible();
  await expect(editor).toHaveText('写作中的正文仍在');
});

test('文稿并排时资料详情保留阅读宽度，返回列表后可继续查找', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = `并排阅读-${Date.now()}`;
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '守灯人记录每一次涨潮。'.repeat(40) },
  });
  expect(created.status()).toBe(200);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await detail.getByRole('button', { name: '更多', exact: true }).click();
  await detail.getByRole('menuitem', { name: /打开 .*\.md/ }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();
  await expect(page.getByTestId('story-entity-list-pane')).not.toBeVisible();
  const box = await detail.boundingBox();
  expect(box!.width).toBeGreaterThanOrEqual(360);
  await expect(detail.getByRole('heading', { name, exact: true })).toBeVisible();
  const summary = await detail.getByTestId('entity-summary').boundingBox();
  expect(summary!.height).toBeLessThanOrEqual(90);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);
  await page.getByRole('button', { name: '返回资料库', exact: true }).click();
  await expect(page.getByTestId('story-entity-list-pane')).toBeVisible();
  await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
});

test('新建资料按钮的浅深色文字均可读', async ({ page }) => {
  for (const theme of ['light', 'dark']) {
    await page.goto('/');
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await openStoryPanel(page);
    const contrast = await measureContrast(page.getByRole('button', { name: '新建资料', exact: true }));
    expect(contrast.ratio, `${theme} 新建资料`).toBeGreaterThanOrEqual(4.5);
  }
});

test('搜索与整行选中保持一致，技术信息默认收起且可查看', async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '灯塔资料视觉验证';
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '守灯人记录每一次涨潮。' },
  });
  expect(created.status()).toBe(200);
  const entity = await created.json();
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await expect(page.getByTestId('story-entity-tally')).toHaveCount(0);
  const createStyle = await page.getByRole('button', { name: '新建资料', exact: true }).evaluate((button) => ({
    height: getComputedStyle(button).height, radius: getComputedStyle(button).borderRadius,
  }));
  expect(createStyle).toEqual({ height: '32px', radius: '8px' });
  const search = page.getByRole('textbox', { name: '搜索设定' });
  await expect(search).toBeVisible();
  await search.fill(name);
  await search.press('Enter');
  await expect(search).toBeVisible();
  await expect(search).toHaveValue(name);
  const treeitem = page.getByRole('treeitem', { name, exact: true });
  await treeitem.click();
  const row = page.locator(`[data-material-id="${entity.id}"]`);
  const more = row.getByRole('button', { name: `${name}（人物）的更多操作` });
  const geometry = await row.evaluate((item) => {
    const button = item.querySelector('button[aria-haspopup="menu"]')!;
    const r = item.getBoundingClientRect();
    const b = button.getBoundingClientRect();
    return { height: r.height, right: r.right, buttonRight: b.right, background: getComputedStyle(item).backgroundColor };
  });
  expect(geometry.height).toBeGreaterThanOrEqual(52);
  expect(geometry.background).not.toBe('rgba(0, 0, 0, 0)');
  expect(geometry.buttonRight).toBeLessThanOrEqual(geometry.right);
  const info = page.getByTestId('story-entity-detail').locator('details').filter({ hasText: '资料信息' });
  await expect(info).not.toHaveAttribute('open', '');
  await info.locator('summary').click();
  const meta = page.getByTestId('entity-header-meta');
  await expect(meta).toContainText(entity.revision_id.slice(0, 12));
  await expect(meta.locator('[title]')).toHaveAttribute('title', entity.revision_id);
  await expect(meta).toContainText('0 条关联');
  await expect(meta).toContainText('0 条证据');
  await more.click();
  await page.getByRole('menu').press('Escape');
  await expect(more).toBeFocused();
  await expect(page.getByRole('menu')).not.toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('materials-desktop.png') });

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('story-entity-detail')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.getByRole('button', { name: '返回资料库' }).click();
  await expect(search).toBeVisible();
  await search.fill('没有匹配的灯塔资料');
  await search.press('Enter');
  const empty = page.getByRole('region', { name: '资料库空状态' });
  await expect(empty.getByRole('heading', { name: '没有找到匹配的资料' })).toBeVisible();
  await expect(empty.getByRole('button', { name: '清除资料筛选' })).toBeVisible();
  await search.fill(name);
  await search.press('Enter');
  await treeitem.click();
  const mobileInfo = page.getByTestId('story-entity-detail').locator('details').filter({ hasText: '资料信息' });
  if (await mobileInfo.getAttribute('open') === null) {
    await mobileInfo.locator('summary').click();
  }
  await expect(page.getByTestId('entity-header-meta')).toContainText('0 条关联');
  await expect(page.getByTestId('entity-header-meta')).toContainText('0 条证据');
  await expect(page.getByText('读取图片槽…', { exact: true })).not.toBeVisible();
  await page.getByRole('button', { name: '故事关联', exact: true }).click();
  const chapters = page.getByTestId('entity-relations-summary').getByText('0 处', { exact: true });
  await expect(chapters).toBeVisible();
  const chapterGeometry = await chapters.evaluate((value) => ({
    width: value.getBoundingClientRect().width, parentWidth: value.parentElement!.getBoundingClientRect().width,
  }));
  expect(chapterGeometry.width).toBeGreaterThan(chapterGeometry.parentWidth / 2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: testInfo.outputPath('materials-mobile.png') });
});

test('设定采用段落阅读，人物性格优先且故事关联按需查看', async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '资料详情行式阅读验证';
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '守灯人的简短介绍' },
  });
  expect(created.status()).toBe(200);
  const row = await created.json();
  const profile = await request.patch(`/api/story/entities/${row.id}/profile?project_id=${project}`, {
    data: { expected_revision_id: row.revision_id, profile: { gender: '女', appearance: '银发', personality: '克制', goals: '守住灯塔，等失踪的同伴归来。', background: '曾是港口的引水人。风暴之后留下守灯，不再出海。' } },
  });
  expect(profile.status()).toBe(200);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('textbox', { name: '搜索设定' }).fill(name);
  await page.getByRole('textbox', { name: '搜索设定' }).press('Enter');
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  const field = detail.getByTestId('profile-read-gender');
  await expect(field).toHaveText('女');
  const extensions = detail.getByRole('region', { name: '扩展属性', exact: true });
  const expandExt = extensions.getByRole('button', { name: '展开扩展属性' });
  const collapseExt = extensions.getByRole('button', { name: '收起扩展属性' });
  const editExt = extensions.getByRole('button', { name: '编辑扩展属性' });
  await expect(expandExt.or(collapseExt).or(editExt).first()).toBeVisible();
  if (await expandExt.isVisible()) await expandExt.click();
  await expect(collapseExt.or(editExt).first()).toBeVisible();
  const profileBox = await detail.getByRole('region', { name: '人物设定', exact: true }).boundingBox();
  const extensionsBox = await extensions.boundingBox();
  expect(profileBox!.y).toBeGreaterThanOrEqual(extensionsBox!.y + extensionsBox!.height);
  const geometry = await field.evaluate((value) => {
    const label = value.closest('dd')!.previousElementSibling!;
    const a = label.getBoundingClientRect();
    const b = value.getBoundingClientRect();
    return { labelBottom: a.bottom, valueTop: b.top, dx: Math.abs(a.x - b.x) };
  });
  expect(geometry.valueTop).toBeGreaterThan(geometry.labelBottom);
  expect(geometry.dx).toBeLessThanOrEqual(2);
  await expect(detail.getByRole('button', { name: '设定', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(detail.getByTestId('entity-relations-summary')).not.toBeVisible();
  const personalityBox = await detail.getByTestId('profile-read-personality').boundingBox();
  const genderBox = await field.boundingBox();
  expect(personalityBox!.y).toBeLessThan(genderBox!.y);
  const titleBox = await detail.getByRole('heading', { name, exact: true }).boundingBox();
  const summaryBox = await detail.getByText('守灯人的简短介绍', { exact: true }).boundingBox();
  expect(summaryBox!.y - (titleBox!.y + titleBox!.height)).toBeLessThanOrEqual(12);
  await detail.getByRole('region', { name: '人物设定', exact: true }).getByRole('button', { name: '编辑', exact: true }).click();
  await expect(detail.getByRole('textbox', { name: '外貌', exact: true })).toHaveValue('银发');
  await detail.getByRole('textbox', { name: '外貌', exact: true }).fill('银发，常穿旧衣');
  await detail.getByRole('button', { name: '故事关联', exact: true }).click();
  await expect(detail.getByTestId('entity-relations-summary')).toBeVisible();
  await detail.getByRole('button', { name: '设定', exact: true }).click();
  await expect(detail.getByRole('textbox', { name: '外貌', exact: true })).toHaveValue('银发，常穿旧衣');
  await detail.getByRole('button', { name: '取消编辑', exact: true }).click();
  await expect(field).toHaveText('女');
  for (const [theme, width, height] of [['light', 1440, 900], ['dark', 916, 1166], ['dark', 390, 844]] as const) {
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.setViewportSize({ width, height });
    await page.reload();
    await openStoryPanel(page);
    await page.getByRole('textbox', { name: '搜索设定' }).fill(name);
    await page.getByRole('textbox', { name: '搜索设定' }).press('Enter');
    await page.getByRole('treeitem', { name, exact: true }).click();
    await expect(detail.getByTestId('profile-read-personality')).toHaveText('克制');
    const bodyContrast = await measureContrast(detail.getByTestId('profile-read-personality'));
    const labelContrast = await measureContrast(detail.locator('dt').filter({ hasText: '性格' }));
    expect(bodyContrast.ratio, `${theme} 设定正文`).toBeGreaterThanOrEqual(4.5);
    expect(labelContrast.ratio, `${theme} 设定标签`).toBeGreaterThanOrEqual(4.5);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.screenshot({ path: testInfo.outputPath(`profile-${theme}-${width}.png`) });
  }
});

test('390px 详情保留正文滚动区、编辑入口与返回列表', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '窄屏资料排版验证';
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '长简介仍需保持正常阅读，不能被图像与操作按钮挤成单字竖排。'.repeat(20) },
  });
  expect(created.status()).toBe(200);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail).toBeVisible();
  await expect(detail.getByRole('button', { name: '编辑资料', exact: true })).toBeVisible();
  const content = page.getByTestId('entity-detail-content');
  const bodyBox = await content.boundingBox();
  expect(bodyBox!.height).toBeGreaterThan(200);
  expect(bodyBox!.y + bodyBox!.height).toBeLessThanOrEqual(844);
  await expect(detail.getByRole('heading', { name: '人物设定' })).toBeAttached();
  await detail.getByRole('heading', { name: '人物设定' }).scrollIntoViewIfNeeded();
  await expect(detail.getByRole('heading', { name: '人物设定' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.getByRole('button', { name: '返回资料库' }).click();
  await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
});
