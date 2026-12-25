import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

for (const theme of ['light', 'dark']) {
  test(`${theme} 低窗口仍能选择对话，向下滚动侧栏可到达设置`, async ({ page, request }, info) => {
    const project = (await (await request.get('/api/config')).json()).story.projectId;
    const title = `低窗口继续写-${theme}-${Date.now()}`;
    expect((await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).ok()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 480 });
    await page.addInitScript(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.goto('/');
    const nav = page.getByTestId('app-nav-rail');
    const sidebar = page.getByRole('complementary', { name: '项目与创作任务' });
    const tasks = sidebar.getByRole('navigation', { name: '当前项目的创作任务' });
    const row = sidebar.getByTestId('sidebar-task-select').filter({ hasText: title });
    await expect(row).toBeAttached();
    expect((await tasks.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await row.click();
    await expect(row).toHaveAttribute('aria-current', 'true');
    await page.screenshot({ path: info.outputPath(`sidebar-short-${theme}.png`) });
    await nav.getByRole('button', { name: '设置', exact: true }).click();
    await expect(page.getByTestId('settings-page')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);
  });
}

test.describe('低高度触屏轨道', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 480 } });
  test('折叠轨道可向下滚到设置，展开后至少留一行可点对话', async ({ page, request }, info) => {
    const project = (await (await request.get('/api/config')).json()).story.projectId;
    const title = `触屏低窗口-${Date.now()}`;
    expect((await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } })).ok()).toBe(true);
    await page.goto('/');
    const nav = page.getByTestId('app-nav-rail');
    const sidebar = page.getByRole('complementary', { name: '项目与创作任务' });
    await nav.getByRole('button', { name: '设置', exact: true }).tap();
    await expect(page.getByTestId('settings-page')).toBeVisible();
    await nav.getByRole('button', { name: '对话', exact: true }).tap();
    await nav.getByRole('button', { name: '展开任务侧栏', exact: true }).tap();
    const tasks = sidebar.getByRole('navigation', { name: '当前项目的创作任务' });
    expect((await tasks.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await sidebar.getByTestId('sidebar-task-select').filter({ hasText: title }).tap();
    await expect(page.getByTestId('settings-pane')).toBeHidden();
    await page.screenshot({ path: info.outputPath('sidebar-short-touch.png') });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });
});

test.describe('低高度折叠对话', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 360 } });
  test('收起对话后标题仍占位，能够再次点开而不被项目导航遮挡', async ({ page }) => {
    await page.goto('/');
    const nav = page.getByTestId('app-nav-rail');
    await nav.getByRole('button', { name: '展开任务侧栏', exact: true }).tap();
    await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toBeVisible();
    await nav.getByRole('button', { name: '折叠任务侧栏', exact: true }).tap();
    await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toHaveCount(0);
    await nav.getByRole('button', { name: '展开任务侧栏', exact: true }).tap();
    await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toBeVisible();
  });
});
