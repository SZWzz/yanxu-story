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
  await page.getByRole('button', { name: '外观与排版', exact: true }).click();
  const row = page.getByTestId('theme-row');
  // 这一族控件是 `role="tab"` 的 SegmentedControl（不是原生 radio），判据按它的真角色写。
  const system = row.getByRole('tab', { name: '跟随系统' });
  await expect(system).toBeVisible();
  await system.click();
  await expect(system).toHaveAttribute('aria-selected', 'true');
  expect(await page.evaluate(() => localStorage.getItem('storyide.theme.v1'))).toBe('system');
});

// These are existing-workspace settings tests; fresh initialization owns a
// separate empty vault in onboarding.spec.ts.
test.beforeAll(async ({ request }) => {
  const config = await (await request.get('/api/config')).json();
  const id = config.defaultStoryProjectId || 'default';
  const catalog = await (await request.get('/api/story/projects')).json();
  if (catalog.projects.some((project: { id: string }) => project.id === id)) return;
  const implicit = catalog.unclaimed_projects.some((project: { id: string }) => project.id === id);
  const response = await request.post(implicit ? `/api/story/projects/${encodeURIComponent(id)}/claim` : '/api/story/projects', { data: { project_id: id, name: '界面设置回归作品' } });
  expect(response.ok()).toBe(true);
});

test('桌面主题快照在异步状态读取期间保持深色首屏', async ({ page }) => {
  await page.addInitScript(() => {
    const frames: boolean[] = [];
    (window as unknown as { appearanceFrames: boolean[] }).appearanceFrames = frames;
    const sample = () => { frames.push(document.documentElement.classList.contains('dark')); if (frames.length < 20) requestAnimationFrame(sample); };
    requestAnimationFrame(sample);
    window.yanxuDesktop = {
      isDesktop: true, initialTheme: 'dark',
      getStatus: () => new Promise(resolve => setTimeout(() => resolve({ phase: 'ready', theme: 'dark', workspaceRoot: '/unknown', serverOrigin: location.origin }), 500)),
      onStatus: () => () => {},
    } as unknown as NonNullable<Window['yanxuDesktop']>;
  });
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
  await page.waitForFunction(() => (window as unknown as { appearanceFrames: boolean[] }).appearanceFrames.length >= 15);
  expect(await page.evaluate(() => (window as unknown as { appearanceFrames: boolean[] }).appearanceFrames.every(Boolean))).toBe(true);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'storyide-dark');
});

/**
 * 2026-11-22 审计 P1-3：深色首屏闪白。
 *
 * 主题原本要等 `App.tsx` 的 `hydrate()` 在 `useEffect` 里跑完才落到 DOM 上，
 * 300KB/s 限速下实测 t=891ms 还是浅色、t=1468ms 才变深 —— 约 500ms 的白闪。
 * 判据因此不能只看"最终是深色"，必须看**首帧**：`DOMContentLoaded` 时
 * `html` 上就该已经有 `dark` 类与 `color-scheme: dark`。
 */
test('深色偏好下，JS 还没到时就已经是深色（不闪白）', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  // 把入口 bundle 拖住 1.5 秒：这正是慢网络下"CSS 已到、JS 未到"的那段窗口。
  // 只拖 JS，不拖 CSS —— 要量的是"样式已生效但 React 还没 hydrate"这一帧。
  await page.route('**/assets/*.js', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue();
  });
  await page.goto('/', { waitUntil: 'commit' });
  // 等 CSS 落地（body 有背景色），但 JS 仍在路上。
  await page.waitForFunction(() => document.body && getComputedStyle(document.body).backgroundColor !== 'rgba(0, 0, 0, 0)');
  const beforeJs = await page.evaluate(() => ({
    dark: document.documentElement.classList.contains('dark'),
    dataTheme: document.documentElement.dataset.theme ?? null,
    colorScheme: getComputedStyle(document.documentElement).colorScheme,
    bodyBg: getComputedStyle(document.body).backgroundColor,
    hydrated: (document.getElementById('root')?.childElementCount ?? 0) > 0,
  }));
  expect(beforeJs.hydrated, 'JS 已经跑完了，这一帧量不到闪白').toBe(false);
  expect(beforeJs.dark, 'JS 未到时 html 还没有 dark 类 —— 这就是那 500ms 白闪').toBe(true);
  expect(beforeJs.dataTheme).toBe('storyide-dark');
  expect(beforeJs.colorScheme).toBe('dark');
});

test('浅色偏好下，JS 还没到时就已经是浅色', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'light'));
  await page.route('**/assets/*.js', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue();
  });
  await page.goto('/', { waitUntil: 'commit' });
  await page.waitForFunction(() => document.body && getComputedStyle(document.body).backgroundColor !== 'rgba(0, 0, 0, 0)');
  const beforeJs = await page.evaluate(() => ({
    dark: document.documentElement.classList.contains('dark'),
    colorScheme: getComputedStyle(document.documentElement).colorScheme,
    hydrated: (document.getElementById('root')?.childElementCount ?? 0) > 0,
  }));
  expect(beforeJs.hydrated).toBe(false);
  expect(beforeJs.dark).toBe(false);
  expect(beforeJs.colorScheme).toBe('light');
});
