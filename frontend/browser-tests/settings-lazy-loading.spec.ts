import { expect, test, type Page } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

async function openDefaultWorkspace(page: Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await expect(page.getByRole('button', { name: '设置', exact: true })).toBeVisible();
}

async function holdNextFeatureScript(page: Page) {
  const initialScripts = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  let requested!: () => void;
  let release!: () => void;
  const requestSeen = new Promise<void>((resolve) => { requested = resolve; });
  const gate = new Promise<void>((resolve) => { release = resolve; });

  await page.route('**/static/assets/*.js', async (route) => {
    if (initialScripts.has(route.request().url())) {
      await route.continue();
      return;
    }
    requested();
    await gate;
    await route.continue();
  });

  return { requestSeen, release };
}

async function holdNextFeatureStylesheet(page: Page) {
  const initialStyles = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(url))));
  let release!: () => void;
  const requestSeen = page.waitForRequest((request) =>
    /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(request.url()) && !initialStyles.has(request.url()),
  { timeout: 10_000 });
  const gate = new Promise<void>((resolve) => { release = resolve; });

  await page.route('**/static/assets/*.css', async (route) => {
    if (initialStyles.has(route.request().url())) {
      await route.continue();
      return;
    }
    await gate;
    await route.continue();
  });

  return { requestSeen, release };
}

test('设置未打开时不拉取设置样式，首开等样式完成后才显示控件', async ({ page }) => {
  await openDefaultWorkspace(page);
  const overlayThemeBefore = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue('--overlay').trim());
  expect(overlayThemeBefore).not.toBe('');
  const held = await holdNextFeatureStylesheet(page);
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await held.requestSeen;
  await expect(page.getByTestId('设置-loading')).toBeVisible();
  await expect(page.getByTestId('settings-page')).not.toBeVisible();

  held.release();
  await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  const overlayTheme = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--overlay').trim());
  expect(overlayTheme).toBe(overlayThemeBefore);

  const nav = page.getByTestId('settings-page').getByRole('navigation', { name: '设置分组' });
  await nav.getByRole('button', { name: '项目与工作区', exact: true }).click();
  const input = page.locator('[data-slot="input"]').first();
  await expect(input).toBeVisible();
  await expect(input).toHaveCSS('height', '36px');
  await nav.getByRole('button', { name: '知识检索与工具选择', exact: true }).click();
  const trigger = page.locator('[data-slot="select-trigger"]:visible').first();
  await expect(trigger).toHaveCSS('cursor', 'pointer');
  await trigger.click();
  const popover = page.locator('.select__popover');
  await expect(popover).toBeVisible();
  const isPortaled = await popover.evaluate((element) =>
    document.body.contains(element) && !element.closest('[data-testid="settings-pane"]'));
  expect(isPortaled).toBe(true);
  await expect(page.locator('[data-slot="list-box-item"]').first()).toHaveCSS('cursor', 'pointer');
});

test('设置 HeroUI 样式在暗色和窄屏下可用', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  await openDefaultWorkspace(page);
  await expect(page.locator('html')).toHaveClass(/dark/u);

  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('button', { name: /设置分组/ })).toBeVisible();
  const expectedBackground = await page.getByTestId('settings-page').evaluate((element) => {
    const probe = document.createElement('span');
    probe.style.backgroundColor = 'var(--surface)';
    element.append(probe);
    const color = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return color;
  });
  await expect(page.getByTestId('settings-page')).toHaveCSS('background-color', expectedBackground);

  const trigger = page.locator('[data-slot="select-trigger"]:visible').first();
  await expect(trigger).toHaveCSS('cursor', 'pointer');
  await trigger.click();
  const popover = page.locator('.select__popover');
  await expect(popover).toBeVisible();
  await expect(page.locator('[data-slot="list-box-item"]').first()).toBeVisible();
  expect(await popover.evaluate((element) => !element.closest('[data-testid="settings-pane"]'))).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test('设置 CSS chunk 失败后可返回工作区并在手动刷新后重新加载', async ({ page }) => {
  await openDefaultWorkspace(page);
  const initialStyles = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(url))));
  let featureStylesheetRequests = 0;
  await page.route('**/static/assets/*.css', async (route) => {
    if (initialStyles.has(route.request().url())) {
      await route.continue();
      return;
    }
    featureStylesheetRequests += 1;
    if (featureStylesheetRequests === 1) {
      await route.abort('connectionreset');
      return;
    }
    await route.continue();
  });

  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('设置-load-error')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('alert')).toContainText('手动刷新页面');
  await page.getByRole('button', { name: '返回工作区' }).click();
  await expect(page.getByTestId('settings-pane')).toBeHidden();

  // A failed stylesheet import is cached with the rejected feature module for this page.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  expect(featureStylesheetRequests).toBe(2);
});

test('设置 chunk 加载期间关闭后，迟到完成不重开面板或抢焦点', async ({ page }) => {
  await openDefaultWorkspace(page);
  const held = await holdNextFeatureScript(page);
  const opener = page.getByRole('button', { name: '设置', exact: true });
  await opener.click();
  await held.requestSeen;
  await expect(page.getByTestId('设置-loading')).toBeVisible();

  await page.keyboard.press('Escape');
  const pane = page.getByTestId('settings-pane');
  await expect(pane).toBeHidden();
  await expect.poll(() => opener.evaluate((element) => element === document.activeElement)).toBe(true);

  held.release();
  await expect(page.getByTestId('settings-page')).toBeAttached({ timeout: 10_000 });
  await expect(pane).toBeHidden();
  await expect.poll(() => opener.evaluate((element) => element === document.activeElement)).toBe(true);
});

test('设置 chunk 迟到完成时，保留作者在工作区其他位置的焦点', async ({ page }) => {
  await openDefaultWorkspace(page);
  const held = await holdNextFeatureScript(page);
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await held.requestSeen;
  await expect(page.getByTestId('设置-loading')).toBeVisible();

  await page.evaluate(() => {
    const target = document.createElement('button');
    target.id = 'fl-settings-focus-target';
    target.textContent = '焦点测试目标';
    document.body.append(target);
    target.focus();
  });

  held.release();
  await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 10_000 });
  await expect.poll(() => page.locator('#fl-settings-focus-target').evaluate(
    (element) => element === document.activeElement,
  )).toBe(true);
});

test('设置 chunk 请求失败后返回工作区，作者手动刷新后可重新加载', async ({ page }) => {
  await openDefaultWorkspace(page);
  const initialScripts = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  let featureRequests = 0;
  let failedUrl = '';
  let retryRequests = 0;
  await page.route('**/static/assets/*.js', async (route) => {
    if (initialScripts.has(route.request().url())) {
      await route.continue();
      return;
    }
    featureRequests += 1;
    if (featureRequests === 1) {
      failedUrl = route.request().url();
      await route.abort('connectionreset');
      return;
    }
    if (route.request().url() === failedUrl) retryRequests += 1;
    await route.continue();
  });

  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('设置-load-error')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('alert')).toContainText('需要更新页面');
  const opener = page.getByRole('button', { name: '设置', exact: true });
  await page.getByRole('button', { name: '返回工作区' }).click();
  await expect(page.getByTestId('settings-pane')).toBeHidden();
  await expect.poll(() => opener.evaluate((element) => element === document.activeElement)).toBe(true);

  // The browser's module map retains an import() failure for this page lifecycle. The
  // author sees the return path first, then explicitly refreshes to begin a new lifecycle.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  expect(failedUrl).not.toBe('');
  expect(retryRequests).toBe(1);
});

test('设置 chunk 加载期间切项目，旧项目的迟到结果不挂到新项目', async ({ page, request }) => {
  const created = await request.post('/api/story/projects', {
    data: { project_id: 'lazy-beta', name: 'Lazy Beta', description: 'lazy-loading isolation test' },
  });
  expect(created.ok()).toBe(true);

  await openDefaultWorkspace(page);
  await page.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('project-switcher')).toBeVisible();
  await page.getByTestId('project-switcher').getByRole('button', { name: '关闭' }).click();
  const held = await holdNextFeatureScript(page);
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await held.requestSeen;
  await expect(page.getByTestId('设置-loading')).toBeVisible();

  await page.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('project-switcher')).toBeVisible();
  await selectAndSwitchProject(page, 'Lazy Beta');
  await expect(page.getByTestId('workspace-status')).toContainText('lazy-beta', { timeout: 10_000 });
  await expect(page.getByTestId('settings-pane')).toHaveCount(0);

  await page.evaluate(() => {
    const target = document.createElement('button');
    target.id = 'fl-project-switch-focus-target';
    target.textContent = '新项目焦点目标';
    document.body.append(target);
    target.focus();
  });

  held.release();
  await expect(page.getByTestId('settings-page')).toHaveCount(0);
  await expect(page.getByTestId('settings-pane')).toHaveCount(0);
  await expect.poll(() => page.locator('#fl-project-switch-focus-target').evaluate(
    (element) => element === document.activeElement,
  )).toBe(true);
});
