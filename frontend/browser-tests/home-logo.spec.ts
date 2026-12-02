import { expect, test, type Locator } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

async function expectLoadedLogo(logo: Locator) {
  await expect(logo).toBeVisible();
  await expect.poll(() => logo.evaluate((node) => {
    const img = node as HTMLImageElement;
    return img.complete && img.naturalWidth > 0;
  })).toBe(true);
  await expect(logo).toHaveCSS('opacity', '1');
}

test('深色首页Logo在冷启动、异步工作面返回和主题切换后保持可见', async ({ page, request }, info) => {
  // 这条用例要切五个工作面，而首次运行会先弹初始化弹窗挡住侧栏。
  // 以前它靠字母序里更早的 spec 顺手把作品建好（`global-ui-polish`），单独跑就红 ——
  // 2026-11-23 补上自己的前置，不再依赖别人的副作用。
  await ensureExistingStoryWorkspace(request);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  await page.goto('/');
  const light = page.locator('img.yanxu-home-logo[src="/static/logo.svg"]');
  const dark = page.locator('img.yanxu-home-logo[src="/static/logo-dark.svg"]');
  await expectLoadedLogo(dark);
  await expect(light).toBeHidden();
  await page.screenshot({ path: info.outputPath('dark-logo-cold-start.png') });
  const aside = page.locator('aside[aria-label="项目与创作任务"]');
  for (const [label, ready] of [
    ['故事资料', '[data-testid="story-panel"]'],
    ['蓝图', '[data-testid="blueprint-workspace"]'],
    ['图谱', '[aria-label="图谱工作面"]'],
    ['设置', '[data-testid="settings-page"]'],
    ['文稿', '[aria-label="文稿工作区"]'],
  ]) {
    await aside.getByRole('button', { name: label, exact: true }).click();
    await expect(page.locator(ready)).toBeVisible();
    await aside.getByRole('button', { name: '首页', exact: true }).click();
    await expectLoadedLogo(dark);
    await expect(light).toBeHidden();
  }
  await page.screenshot({ path: info.outputPath('dark-logo-after-navigation.png') });
  await page.evaluate(() => document.documentElement.classList.remove('dark'));
  await expectLoadedLogo(light);
  await expect(dark).toBeHidden();
  await page.evaluate(() => document.documentElement.classList.add('dark'));
  await expectLoadedLogo(dark);
  await expect(light).toBeHidden();
});
