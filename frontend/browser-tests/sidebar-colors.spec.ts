import { expect, test, type Page } from '@playwright/test';

async function palette(page: Page) {
  return page.locator('aside[aria-label="项目与创作任务"]').evaluate((aside) => {
    const rail = aside.parentElement!;
    const style = getComputedStyle(aside);
    return {
      background: style.backgroundColor,
      color: style.color,
      railBackground: getComputedStyle(rail).backgroundColor,
      railShadow: getComputedStyle(rail).boxShadow,
      // Separators and project controls also inherit these frame tokens.
      tokens: ['--page', '--canvas', '--line', '--line-strong', '--line-soft', '--shadow-card']
        .map((token) => style.getPropertyValue(token).trim()),
    };
  });
}

for (const theme of ['light', 'dark'] as const) {
  for (const layout of ['expanded', 'collapsed', 'drawer'] as const) {
    test(`${theme} ${layout}：切换功能不改变侧栏底色、分隔线和阴影`, async ({ page }, testInfo) => {
      await page.setViewportSize(layout === 'drawer'
        ? { width: 390, height: 844 } : { width: 1440, height: 900 });
      await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.goto('/');
      const aside = page.locator('aside[aria-label="项目与创作任务"]');
      await expect(aside).toBeVisible();
      async function revealRail() {
        if (layout === 'drawer' && await page.getByRole('button', { name: '展开任务侧栏' }).isVisible()) {
          await page.getByRole('button', { name: '展开任务侧栏' }).click();
        }
      }
      await revealRail();
      if (layout === 'collapsed') await aside.getByRole('button', { name: '折叠任务侧栏' }).click();
      // Let the width/shadow transition finish before collecting the baseline.
      await page.waitForTimeout(300);
      const baseline = await palette(page);
      expect(baseline.background).not.toBe('rgba(0, 0, 0, 0)');

      for (const [label, target] of [
        ['故事资料', '[data-testid="story-panel"]'],
        ['图谱', '[aria-label="图谱工作面"]'],
        ['蓝图', '[data-testid="blueprint-workspace"]'],
        ['交付', '[data-testid="delivery-panel"]'],
        ['文稿', '[aria-label="文稿工作区"]'],
        ['设置', '[data-testid="settings-page"]'],
        ['首页', '[data-testid="agent-workspace"]'],
      ]) {
        await revealRail();
        await aside.getByRole('button', { name: label, exact: true }).click();
        if (label !== '首页') await expect(page.locator(target)).toBeVisible();
        await revealRail();
        await expect.poll(() => palette(page), { message: `${label} 改变了侧栏颜色` }).toEqual(baseline);
        if (label === '交付') await page.screenshot({ path: testInfo.outputPath('sidebar-delivery.png') });
      }
    });
  }
}
