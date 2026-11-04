import { expect, test } from '@playwright/test';

/**
 * F02 的主题三态（作者 2026-09-25 裁定 G3：新增「跟随系统」并把服务端 `defaultTheme` 接上）。
 *
 * 判据必须落在浏览器上：`.dark` 类与 `data-theme` 属性是界面真正读的东西，
 * 而"跟随系统"要跟着**变** —— 只有 `emulateMedia` 能证明这不是一次开机读数。
 */

async function documentElement(page: import('@playwright/test').Page) {
  return page.evaluate(() => ({
    dark: document.documentElement.classList.contains('dark'),
    dataTheme: document.documentElement.dataset.theme ?? null,
  }));
}

test('跟随系统：系统换深浅，界面当场跟上', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'system'));
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/');
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  expect((await documentElement(page)).dark).toBe(true);

  await page.emulateMedia({ colorScheme: 'light' });
  await page.waitForTimeout(300);
  expect((await documentElement(page)).dark).toBe(false);

  // 存下来的必须是「跟随系统」这个选择本身：一次深色解析被写成永久偏好就拧不回来了。
  expect(await page.evaluate(() => localStorage.getItem('storyide.theme.v1'))).toBe('system');
});

test('没有已存偏好时，服务端 defaultTheme 说话，而且不替作者写偏好', async ({ page, request }) => {
  const config = await (await request.get('/api/config')).json();
  // 服务端那一格允许写主题 id（storyide-dark）也允许写裸的 light/dark，判据按同一把尺子读。
  const wantDark = String(config.defaultTheme).toLowerCase().includes('dark');
  await page.emulateMedia({ colorScheme: wantDark ? 'light' : 'dark' });
  await page.goto('/');
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  const state = await documentElement(page);
  expect(state.dark, `config.defaultTheme=${config.defaultTheme}`).toBe(wantDark);
  expect(state.dataTheme).toBe(wantDark ? 'storyide-dark' : 'storyide-light');
  // 预置不是偏好：不许留下任何存储。
  expect(await page.evaluate(() => localStorage.getItem('storyide.theme.v1'))).toBeNull();
});

test('作者存过的偏好压过服务端默认', async ({ page, request }) => {
  const config = await (await request.get('/api/config')).json();
  const opposite = String(config.defaultTheme).toLowerCase().includes('dark') ? 'light' : 'dark';
  await page.addInitScript((value) => localStorage.setItem('storyide.theme.v1', value), opposite);
  await page.goto('/');
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  expect((await documentElement(page)).dataTheme).toBe(opposite === 'dark' ? 'storyide-dark' : 'storyide-light');
});

test('设置里能选到「跟随系统」', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('button', { name: '外观', exact: true }).click();
  const row = page.getByTestId('theme-row');
  // 这一族控件是 `role="tab"` 的 SegmentedControl（不是原生 radio），判据按它的真角色写。
  const system = row.getByRole('tab', { name: '跟随系统' });
  await expect(system).toBeVisible();
  await system.click();
  await expect(system).toHaveAttribute('aria-selected', 'true');
  expect(await page.evaluate(() => localStorage.getItem('storyide.theme.v1'))).toBe('system');
});
