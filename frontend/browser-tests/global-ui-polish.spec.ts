import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

test('浅深色侧栏的真实键盘焦点具有可见对比度，折叠后仍可辨认', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  for (const theme of ['light', 'dark']) {
    await page.goto('/');
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    const expand = page.getByRole('button', { name: '展开任务侧栏', exact: true });
    if (await expand.isVisible()) await expand.click();
    for (const collapsed of [false, true]) {
      if (collapsed) await page.getByRole('button', { name: '折叠任务侧栏', exact: true }).click();
      await expect.poll(async () => (await page.getByTestId('app-nav-rail').boundingBox())?.width).toBe(156);
      if (collapsed) {
        await expect(page.getByRole('complementary', { name: '项目与创作任务' })).toHaveCount(0);
      } else {
        await expect.poll(async () => (await page.getByRole('complementary', { name: '项目与创作任务' }).boundingBox())?.width).toBe(264);
      }
      const sidebar = page.getByTestId('app-nav-rail');
      await page.keyboard.press('Tab');
      const project = sidebar.getByRole('button', { name: '切换项目', exact: true });
      await project.focus();
      const sample = await project.evaluate(button => {
        const style = getComputedStyle(button);
        const colors = style.boxShadow.match(/oklch\([^)]+\)|rgba?\([^)]+\)/g) ?? [];
        const ring = style.outlineStyle !== 'none' ? style.outlineColor : [...colors].reverse().find(color => !color.includes('0, 0, 0, 0')) ?? 'transparent';
        let parent: Element | null = button;
        let background = 'transparent';
        while (parent) {
          const color = getComputedStyle(parent).backgroundColor;
          if (color !== 'rgba(0, 0, 0, 0)' && color !== 'transparent') { background = color; break; }
          parent = parent.parentElement;
        }
        const luminance = (color: string) => {
          const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
          const ctx = canvas.getContext('2d')!; ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1);
          const data = ctx.getImageData(0, 0, 1, 1).data;
          const values = [...data].slice(0, 3).map(channel => { const x = channel / 255; return x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; });
          return values[0] * .2126 + values[1] * .7152 + values[2] * .0722;
        };
        const a = luminance(ring), b = luminance(background);
        return { insetRing: style.getPropertyValue('--tw-inset-ring-color').trim(), ringColor: style.getPropertyValue('--tw-ring-color').trim(), accent: style.getPropertyValue('--accent').trim(), focusVisible: button.matches(':focus-visible'), ring, background, ratio: (Math.max(a, b) + .05) / (Math.min(a, b) + .05) };
      });
      expect(sample.focusVisible).toBe(true);
      expect(sample.ringColor || sample.insetRing).toBe(sample.accent);
      await info.attach(`focus-${theme}-${collapsed}`, { body: JSON.stringify(sample), contentType: 'application/json' });
      await page.screenshot({ path: info.outputPath(`focus-${theme}-${collapsed}.png`) });
      expect(sample.ratio, `${theme} collapsed=${collapsed}: ${JSON.stringify(sample)}`).toBeGreaterThanOrEqual(3);
    }
  }
});

test.describe('粗指针交互', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  test('侧栏与输入区触控目标完整落在容器内，设置操作至少44px高', async ({ page }) => {
    await page.goto('/');
    const sidebar = page.getByTestId('app-nav-rail');
    const project = sidebar.getByRole('button', { name: '切换项目', exact: true });
    await expect(project).toBeVisible();
    const box = await project.boundingBox();
    expect(box!.width).toBeGreaterThanOrEqual(32);
    expect(box!.height).toBeGreaterThanOrEqual(32);
    const rail = await page.getByTestId('app-nav-rail').boundingBox();
    expect(rail!.width).toBeGreaterThanOrEqual(box!.width);
    for (const label of ['发送', '添加附件', '打开模型设置']) {
      const control = page.getByTestId('composer').getByRole('button', { name: label, exact: true });
      const bounds = await control.boundingBox();
      expect(bounds!.height, label).toBeGreaterThanOrEqual(44);
    }
    await sidebar.getByRole('button', { name: '设置', exact: true }).tap();
    const settings = page.getByTestId('settings-panel');
    await expect(settings).toBeVisible();
    const moreProviders = settings.getByRole('button', { name: /配置更多供应商/ });
    if (await moreProviders.isVisible()) await moreProviders.click();
    await settings.getByTestId('shared-provider-pool').getByRole('button', { name: /OpenAI/i }).first().click();
    for (const label of ['保存供应商配置', '测试连接']) {
      const bounds = await settings.getByRole('button', { name: label, exact: true }).boundingBox();
      expect(bounds!.height, label).toBeGreaterThanOrEqual(44);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });
});
