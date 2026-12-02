import { expect, test } from '@playwright/test';
import { openStoryPanel } from './story-navigation';
import { measureContrast } from './contrast';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test('资料类型可直接切换，筛选保留关键词并可返回全部类型', async ({ page, request }) => {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const prefix = `档案分类${Date.now()}`;
  for (const [kind, suffix] of [['character', '人物'], ['place', '地点']]) {
    const result = await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind, name: `${prefix}${suffix}`, summary: '用于资料分类验证' },
    });
    expect(result.status()).toBe(200);
  }
  await page.goto('/');
  await openStoryPanel(page);
  const search = page.getByRole('textbox', { name: '搜索设定', exact: true });
  await search.fill(prefix);
  await search.press('Enter');
  const nav = page.getByRole('navigation', { name: '资料类型', exact: true });
  await expect(nav).toBeVisible();
  await nav.getByRole('button', { name: '人物', exact: true }).click();
  await expect(nav.getByRole('button', { name: '人物', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('treeitem', { name: `${prefix}人物`, exact: true })).toBeVisible();
  await expect(page.getByRole('treeitem', { name: `${prefix}地点`, exact: true })).toHaveCount(0);
  await expect(search).toHaveValue(prefix);
  await nav.getByRole('button', { name: '全部类型', exact: true }).click();
  await expect(page.getByRole('treeitem', { name: `${prefix}地点`, exact: true })).toBeVisible();
});

test('长故事线操作在浅深色与窄窗口中完整可达，详情没有内部横向截断', async ({ page, request }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '沈知微';
  const result = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '旧港的守灯人，曾经随商船远航。风暴之后，她留在灯塔，一边记录潮汐与来往船只，一边寻找失踪同伴留下的线索。她相信有些约定值得等待，也知道海上的答案需要自己去找。' },
  });
  expect(result.status()).toBe(200);
  const entity = await result.json();
  expect((await request.patch(`/api/story/entities/${entity.id}/profile?project_id=${project}`, {
    data: { expected_revision_id: entity.revision_id, profile: {
      personality: '沉静、敏锐，习惯先听别人把话说完。遇到关乎同伴的事，会比平时更执着。',
      goals: '查清最后一次归航的真相，让灯塔重新成为船只可以信赖的路标。',
      appearance: '常穿深色旧外套，袖口带着海盐的痕迹，随身携带一本潮汐记录册。',
      background: '曾是商船上的领航员。三年前的风暴让她失去了同伴，也让她回到旧港接下守灯的工作。',
    } },
  })).status()).toBe(200);
  for (const title of ['漫长冬夜里的第一次归航与失踪者的来信', '旧灯塔守望者与雾海远行者的约定', 'TheUnbrokenLongStoryThreadNameWithoutAnySpaces']) {
    const thread = await request.post(`/api/story/threads?project_id=${project}`, {
      data: { title, entity_ids: [entity.id], chapter_ids: [] },
    });
    expect(thread.status()).toBe(200);
  }
  for (const [theme, width] of [['light', 1440], ['dark', 1440], ['dark', 780], ['dark', 390]] as const) {
    await page.goto('/');
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.setViewportSize({ width, height: 1000 });
    await page.reload();
    await openStoryPanel(page);
    await expect(page.getByRole('treeitem', { name, exact: true })).toBeVisible();
    await page.screenshot({ animations: 'disabled', path: testInfo.outputPath(`materials-list-${theme}-${width}.png`) });
    await page.getByRole('textbox', { name: '搜索设定', exact: true }).fill(name);
    await page.getByRole('textbox', { name: '搜索设定', exact: true }).press('Enter');
    await expect(page.getByTestId('story-entity-row')).toHaveCount(1);
    await page.getByRole('treeitem', { name, exact: true }).click();
    const detail = page.getByTestId('story-entity-detail');
    const personality = detail.getByTestId('profile-read-personality');
    await expect(personality).toBeVisible();
    await expect(detail.getByText('正在读取扩展属性…', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('treeitem', { name, exact: true, includeHidden: true })).toBeAttached();
    expect((await measureContrast(personality)).ratio).toBeGreaterThanOrEqual(4.5);
    expect((await measureContrast(detail.getByTestId('entity-summary'))).ratio).toBeGreaterThanOrEqual(4.5);
    await page.screenshot({ animations: 'disabled', path: testInfo.outputPath(`materials-profile-${theme}-${width}.png`) });
    await detail.getByRole('button', { name: '故事关联', exact: true }).click();
    const summary = detail.getByTestId('entity-relations-summary');
    await expect(summary.getByRole('button', { name: /编辑故事线/ })).toHaveCount(3);
    const geometry = await summary.evaluate((section) => {
      const content = section.closest('[data-testid="entity-detail-content"]')!;
      const bounds = content.getBoundingClientRect();
      return {
        scrollWidth: content.scrollWidth, clientWidth: content.clientWidth,
        clipped: [...section.querySelectorAll('button')].some((button) => {
          const rect = button.getBoundingClientRect();
          return rect.right > bounds.right + 1 || rect.left < bounds.left - 1;
        }),
      };
    });
    expect(geometry.clipped, `${theme} ${width}px 的故事线操作`).toBe(false);
    expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.clientWidth + 1);
    await page.screenshot({ animations: 'disabled', path: testInfo.outputPath(`materials-story-${theme}-${width}.png`) });
  }
});

test('目录底部的更多菜单不会被滚动区裁切，菜单项可命中并由Esc返回焦点', async ({ page, request }) => {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  let lastId = '';
  for (let index = 0; index < 8; index++) {
    const response = await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind: 'term', name: `菜单边界验证${index}`, summary: '目录中的一条资料' },
    });
    expect(response.status()).toBe(200);
    lastId = (await response.json()).id;
  }
  await page.setViewportSize({ width: 1440, height: 480 });
  await page.goto('/');
  await openStoryPanel(page);
  const search = page.getByRole('textbox', { name: '搜索设定', exact: true });
  await search.fill('菜单边界验证');
  await search.press('Enter');
  const trigger = page.locator(`[data-material-id="${lastId}"]`).getByRole('button', { name: /更多操作/ });
  await trigger.click();
  const menu = page.getByRole('menu', { name: /菜单边界验证7/ });
  await expect(menu).toBeVisible();
  const hits = await menu.evaluate((element) => [...element.querySelectorAll('button')].map((button) => {
    const rect = button.getBoundingClientRect();
    const target = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
    return { name: button.textContent, x: rect.x, y: rect.y, width: rect.width, height: rect.height,
      hit: button.contains(target), target: target?.outerHTML.slice(0, 180) };
  }));
  expect(hits.every((row) => row.hit), JSON.stringify(hits)).toBe(true);
  await menu.press('Escape');
  await expect(menu).not.toBeVisible();
  await expect(trigger).toBeFocused();
});

test('列表更多按钮随悬停显示，键盘聚焦和菜单展开期间保持显示', async ({ page, request }) => {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const name = '悬停操作验证';
  const response = await request.post(`/api/story/entities?project_id=${project}`, {
    data: { kind: 'character', name, summary: '检查资料行操作的显示时机' },
  });
  expect(response.status()).toBe(200);
  const entity = await response.json();
  for (const theme of ['light', 'dark']) {
    await page.goto('/');
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await openStoryPanel(page);
    const row = page.locator(`[data-material-id="${entity.id}"]`);
    const more = row.getByRole('button', { name: /更多操作/ });
    await expect(row).toBeVisible();
    await page.mouse.move(1, 1);
    await expect(more).toHaveCSS('opacity', '0');
    await row.hover();
    await expect(more).toHaveCSS('opacity', '1');
    await page.mouse.move(1, 1);
    await expect(more).toHaveCSS('opacity', '0');
    await more.focus();
    await expect(more).toHaveCSS('opacity', '1');
    await more.press('Enter');
    const menu = page.getByRole('menu', { name: new RegExp(name) });
    await expect(menu).toBeVisible();
    await page.mouse.move(1, 1);
    await expect(more).toHaveCSS('opacity', '1');
    await menu.press('Escape');
    await expect(more).toBeFocused();
    await expect(more).toHaveCSS('opacity', '1');
  }
});

test.describe('触屏资料操作', () => {
  test.use({ hasTouch: true });
  test('没有悬停能力时更多入口常驻', async ({ page, request }) => {
    const project = (await (await request.get('/api/config')).json()).story.projectId;
    const response = await request.post(`/api/story/entities?project_id=${project}`, {
      data: { kind: 'place', name: '触屏入口验证', summary: '' },
    });
    expect(response.status()).toBe(200);
    const entity = await response.json();
    await page.goto('/');
    await openStoryPanel(page);
    await page.getByPlaceholder('搜索名称、别名或简介').fill('触屏入口验证');
    const more = page.locator(`[data-material-id="${entity.id}"]`).getByRole('button', { name: /更多操作/ });
    await expect(more).toBeVisible();
    await expect(more).toHaveCSS('opacity', '1');
    await more.tap();
    await expect(page.getByRole('menu', { name: /触屏入口验证/ })).toBeVisible();
  });
});
