import { expect, test, type Locator, type Page } from '@playwright/test';
import { expectAccessibleContrast, measureContrast } from './contrast';

async function openWorkspace(page: Page, theme: 'light' | 'dark') {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), theme);
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
}

async function appearance(control: Locator) {
  return control.evaluate((node) => {
    const css = getComputedStyle(node);
    const shadow = css.boxShadow;
    const normalizedShadow = shadow === 'none' || shadow.split(/,(?![^(]*\))/).every((part) => /rgba\(\s*\d+,\s*\d+,\s*\d+,\s*0(?:\.0+)?\s*\)/.test(part))
      ? 'none'
      : shadow;
    return {
      background: css.backgroundColor, border: css.borderTopColor,
      width: css.borderTopWidth, radius: css.borderTopLeftRadius,
      font: css.fontSize, shadow: normalizedShadow,
    };
  });
}

for (const theme of ['light', 'dark'] as const) {
  test(`${theme}：各工作面与浮层共享墨青强调色，主按钮文字可读`, async ({ page }, info) => {
    await openWorkspace(page, theme);
    const accent = await page.locator('html').evaluate((node) => {
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 1;
      const ctx = canvas.getContext('2d')!;
      ctx.fillStyle = getComputedStyle(node).getPropertyValue('--accent');
      ctx.fillRect(0, 0, 1, 1);
      return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
    });
    // 当前主题是 Palette A（紫蓝 #5757C3），强调色不是中性灰，主按钮对比度仍须达标。
    expect(Math.max(...accent) - Math.min(...accent)).toBeGreaterThan(20);
    await page.screenshot({ path: info.outputPath(`home-${theme}.png`) });

    const aside = page.getByTestId('app-nav-rail');
    for (const [label, target] of [
      ['故事资料', '[data-testid="story-panel"]'],
      ['图谱', '[aria-label="图谱工作面"]'],
      ['蓝图', '[data-testid="blueprint-workspace"]'],
      ['交付', '[data-testid="delivery-panel"]'],
      ['文稿', '[aria-label="文稿工作区"]'],
    ]) {
      await aside.getByRole('button', { name: label, exact: true }).click();
      await expect(page.locator(target)).toBeVisible();
      await expect(page.locator(target)).toHaveCSS('color', await aside.evaluate((node) => getComputedStyle(node).color));
    }
    await aside.getByRole('button', { name: '设置', exact: true }).click();
    const settings = page.getByTestId('settings-page');
    await expect(settings).toBeVisible();
    const moreProviders = settings.getByRole('button', { name: /添加模型服务/ });
    if (await moreProviders.isVisible()) await moreProviders.click();
    await settings.getByTestId('shared-provider-pool').getByRole('button', { name: /OpenAI/i }).first().click();
    const save = settings.getByRole('button', { name: '保存设置', exact: true });
    expectAccessibleContrast(await measureContrast(save), `${theme} 保存主动作`);
    await expect(save).toHaveCSS('border-radius', '8px');
    await page.screenshot({ path: info.outputPath(`settings-${theme}.png`) });
  });

  test(`${theme}：资料的文本、多行和选择字段采用同一视觉基线`, async ({ page }, info) => {
    await openWorkspace(page, theme);
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '故事资料' }).click();
    await page.getByTestId('story-panel').getByRole('button', { name: '新建资料', exact: true }).click();
    const form = page.getByRole('form', { name: '新建资料表单' });
    await expect(form).toBeVisible();
    const input = form.locator('input:not([type="hidden"])').first();
    const textarea = form.locator('textarea').first();
    const select = form.locator('[data-slot="select-trigger"]').first();
    await page.getByRole('heading', { name: '新建资料', exact: true }).click();
    await page.mouse.move(1420, 10);
    await page.waitForTimeout(250);
    const baseline = await appearance(input);
    expect(baseline.width).toBe('1px');
    expect(baseline.radius).toBe('8px');
    expect(baseline.font).toBe('14px');
    for (const control of [textarea, select]) expect(await appearance(control)).toEqual(baseline);
    await expect(select.locator('[data-slot="select-value"]')).toHaveCSS('font-size', '14px');
    await input.focus();
    expect((await appearance(input)).shadow).not.toBe(baseline.shadow);
    expectAccessibleContrast(await measureContrast(form.locator('label').first()), `${theme} 字段标签`);
    await page.screenshot({ path: info.outputPath(`material-fields-${theme}.png`) });
    await select.click();
    const option = page.getByRole('listbox').getByRole('option').first();
    await expect(option).toBeVisible();
    await expect(option).toHaveCSS('font-size', '14px');
    expectAccessibleContrast(await measureContrast(option), `${theme} 资料类型选项`);
    await page.keyboard.press('Escape');
    await expect(select).toBeFocused();
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: info.outputPath(`material-fields-${theme}-390.png`) });

    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole('button', { name: '设置', exact: true }).click();
    const settings = page.getByTestId('settings-page');
    await settings.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '项目与工作区', exact: true }).click();
    await expect(settings.getByTestId('workspace-panel')).toBeVisible();
    await page.mouse.move(1420, 10);
    await page.waitForTimeout(250);
    expect(await appearance(settings.getByRole('searchbox', { name: '查找设置' }))).toEqual(baseline);
    expect(await appearance(settings.getByLabel('项目名字', { exact: true }))).toEqual(baseline);
  });
}
