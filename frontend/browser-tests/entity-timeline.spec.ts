import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';

let project = '';
let stamp = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeEach(async ({ request }, testInfo) => {
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 12);
});

test('author timeline waits for a chosen position and stays within narrow and wide layouts', async ({ page, request }) => {
  const createdEntity = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name: `时点人物-${stamp}`, summary: '浏览器隔离验收资料' },
  });
  expect(createdEntity.status()).toBe(200);
  const entity = await createdEntity.json() as { id: string };

  const createdPosition = await request.post(`/api/story/positions?project_id=${project}`, {
    data: { label: `顺序待定-${stamp}`, ordinal: null },
  });
  expect(createdPosition.status()).toBe(200);
  const position = await createdPosition.json() as { id: string };

  await page.goto('/');
  await openStoryPanel(page);
  await page.getByRole('treeitem', { name: new RegExp(`时点人物-${stamp}`) }).click();

  const detail = page.getByTestId('story-entity-detail');
  const timeline = detail.getByRole('region', { name: '故事时点与资料依据' });
  const chooser = timeline.getByRole('combobox', { name: '查看故事时点' });
  await expect(chooser).toHaveValue('');
  await expect(timeline).toContainText('选择一个故事位置');

  const timelineResponsePromise = page.waitForResponse((response) =>
    response.url().includes(`/api/story/entities/${entity.id}/timeline`) &&
    response.url().includes(`position_id=${position.id}`),
  );
  await chooser.focus();
  await chooser.press('ArrowDown');
  await chooser.press('Enter');
  const timelineResponse = await timelineResponsePromise;
  expect(timelineResponse.status()).toBe(200);
  await expect(chooser).toHaveValue(position.id);
  await expect(timeline).toContainText(`故事位置：顺序待定-${stamp}`);
  await expect(timeline).toContainText('故事顺序尚未登记');
  await expect(timeline).toContainText('此位置还没有关联事件');
  await expect(timeline).toContainText('暂无已登记关系');

  for (const width of [560, 1600]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(timeline).toBeVisible();
    const fits = await timeline.evaluate((element) => element.scrollWidth <= element.clientWidth + 1);
    expect(fits, `timeline content should fit at ${width}px`).toBe(true);
  }
  const documentFits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  expect(documentFits).toBe(true);
});
