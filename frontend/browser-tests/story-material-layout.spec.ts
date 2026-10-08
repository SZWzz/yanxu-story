import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';
import { measureContrast } from './contrast';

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

test('搜索按需展开、整行选中和卡头依据摘要，与窄屏切换保持一致', async ({ page, request }, testInfo) => {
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
  await expect(search).not.toBeVisible();
  await page.getByRole('button', { name: '搜索设定', exact: true }).click();
  await expect(search).toBeVisible();
  await search.fill(name);
  await search.press('Enter');
  await expect(search).not.toBeVisible();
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
  await page.getByRole('button', { name: '搜索设定', exact: true }).click();
  await expect(search).toBeVisible();
  await search.fill('没有匹配的灯塔资料');
  await search.press('Enter');
  await expect(page.getByRole('tree', { name: '资料库列表' })).toContainText('这一面还没有条目');
  await page.getByRole('button', { name: '搜索设定', exact: true }).click();
  await search.fill(name);
  await search.press('Enter');
  await treeitem.click();
  await expect(page.getByTestId('entity-header-meta')).toContainText('0 条关联');
  await expect(page.getByTestId('entity-header-meta')).toContainText('0 条证据');
  await expect(page.getByText('读取图片槽…', { exact: true })).not.toBeVisible();
  const chapters = page.getByTestId('entity-relations-summary').getByText('0 处', { exact: true });
  await expect(chapters).toBeVisible();
  const chapterGeometry = await chapters.evaluate((value) => ({
    width: value.getBoundingClientRect().width, parentWidth: value.parentElement!.getBoundingClientRect().width,
  }));
  expect(chapterGeometry.width).toBeGreaterThan(chapterGeometry.parentWidth / 2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: testInfo.outputPath('materials-mobile.png') });
});

test('第二栏档案按标签和值横向对齐，标题与简介紧邻', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '资料详情行式阅读验证';
  const created = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '守灯人的简短介绍' },
  });
  expect(created.status()).toBe(200);
  const row = await created.json();
  const profile = await request.patch(`/api/story/entities/${row.id}/profile?project_id=${project}`, {
    data: { expected_revision_id: row.revision_id, profile: { gender: '女', appearance: '银发', personality: '克制' } },
  });
  expect(profile.status()).toBe(200);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  const field = detail.getByTestId('profile-read-gender');
  await expect(field).toHaveText('女');
  const geometry = await field.evaluate((value) => {
    const label = value.closest('dd')!.previousElementSibling!;
    const a = label.getBoundingClientRect();
    const b = value.getBoundingClientRect();
    return { labelRight: a.right, valueLeft: b.left, dy: Math.abs(a.y - b.y) };
  });
  expect(geometry.valueLeft).toBeGreaterThan(geometry.labelRight);
  expect(geometry.dy).toBeLessThanOrEqual(2);
  const titleBox = await detail.getByRole('heading', { name, exact: true }).boundingBox();
  const summaryBox = await detail.getByText('守灯人的简短介绍', { exact: true }).boundingBox();
  expect(summaryBox!.y - (titleBox!.y + titleBox!.height)).toBeLessThanOrEqual(12);
  await detail.getByRole('region', { name: '人物设定', exact: true }).getByRole('button', { name: '编辑', exact: true }).click();
  await expect(detail.getByRole('textbox', { name: '外貌', exact: true })).toHaveValue('银发');
  await detail.getByRole('button', { name: '取消编辑', exact: true }).click();
  await expect(field).toHaveText('女');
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
  await page.getByRole('treeitem', { name, exact: true }).click();
  const detail = page.getByTestId('story-entity-detail');
  await expect(detail).toBeVisible();
  await expect(detail.getByRole('button', { name: '编辑资料' })).toBeVisible();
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
