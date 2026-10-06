import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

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
