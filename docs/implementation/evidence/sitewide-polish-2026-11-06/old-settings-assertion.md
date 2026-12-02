# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: settings-lazy-loading.spec.ts >> 设置 HeroUI 样式在暗色和窄屏下可用
- Location: browser-tests/settings-lazy-loading.spec.ts:86:1

# Error details

```
Error: expect(locator).toHaveCSS(expected) failed

Locator:  getByTestId('settings-page')
Expected: "rgb(29, 31, 34)"
Received: "oklch(0.235 0.008 205)"
Timeout:  5000ms

Call log:
  - Expect "toHaveCSS" getByTestId('settings-page') with timeout 5000ms
  - waiting for getByTestId('settings-page')
    14 × locator resolved to <section tabindex="-1" aria-label="设置" data-testid="settings-page" data-layout="figma-settings" data-theme-frame="theme-v2-canvas" class="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-4 overflow-hidden rounded-window bg-page-v2 p-3 text-ui shadow-figma-workspace md:p-5">…</section>
       - unexpected value "oklch(0.235 0.008 205)"

```

```yaml
- region "设置":
  - heading "设置" [level=1]
  - button "返回工作区"
  - text: 设置分组
  - button "模型与连接 设置分组": 模型与连接
  - region "模型与连接设置"
```

# Test source

```ts
  1   | import { expect, test, type Page } from '@playwright/test';
  2   | import { selectAndSwitchProject } from './project-switcher';
  3   | 
  4   | async function openDefaultWorkspace(page: Page) {
  5   |   await page.goto('/', { waitUntil: 'domcontentloaded' });
  6   |   await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  7   |   await expect(page.getByRole('button', { name: '设置', exact: true })).toBeVisible();
  8   | }
  9   | 
  10  | async function holdNextFeatureScript(page: Page) {
  11  |   const initialScripts = new Set(await page.evaluate(() =>
  12  |     performance.getEntriesByType('resource')
  13  |       .map((entry) => entry.name)
  14  |       .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  15  |   let requested!: () => void;
  16  |   let release!: () => void;
  17  |   const requestSeen = new Promise<void>((resolve) => { requested = resolve; });
  18  |   const gate = new Promise<void>((resolve) => { release = resolve; });
  19  | 
  20  |   await page.route('**/static/assets/*.js', async (route) => {
  21  |     if (initialScripts.has(route.request().url())) {
  22  |       await route.continue();
  23  |       return;
  24  |     }
  25  |     requested();
  26  |     await gate;
  27  |     await route.continue();
  28  |   });
  29  | 
  30  |   return { requestSeen, release };
  31  | }
  32  | 
  33  | async function holdNextFeatureStylesheet(page: Page) {
  34  |   const initialStyles = new Set(await page.evaluate(() =>
  35  |     performance.getEntriesByType('resource')
  36  |       .map((entry) => entry.name)
  37  |       .filter((url) => /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(url))));
  38  |   let release!: () => void;
  39  |   const requestSeen = page.waitForRequest((request) =>
  40  |     /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(request.url()) && !initialStyles.has(request.url()),
  41  |   { timeout: 10_000 });
  42  |   const gate = new Promise<void>((resolve) => { release = resolve; });
  43  | 
  44  |   await page.route('**/static/assets/*.css', async (route) => {
  45  |     if (initialStyles.has(route.request().url())) {
  46  |       await route.continue();
  47  |       return;
  48  |     }
  49  |     await gate;
  50  |     await route.continue();
  51  |   });
  52  | 
  53  |   return { requestSeen, release };
  54  | }
  55  | 
  56  | test('设置未打开时不拉取设置样式，首开等样式完成后才显示控件', async ({ page }) => {
  57  |   await openDefaultWorkspace(page);
  58  |   const overlayThemeBefore = await page.evaluate(() =>
  59  |     getComputedStyle(document.documentElement).getPropertyValue('--overlay').trim());
  60  |   expect(overlayThemeBefore).not.toBe('');
  61  |   const held = await holdNextFeatureStylesheet(page);
  62  |   await page.getByRole('button', { name: '设置', exact: true }).click();
  63  |   await held.requestSeen;
  64  |   await expect(page.getByTestId('设置-loading')).toBeVisible();
  65  |   await expect(page.getByTestId('settings-page')).not.toBeVisible();
  66  | 
  67  |   held.release();
  68  |   await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  69  |   const overlayTheme = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--overlay').trim());
  70  |   expect(overlayTheme).toBe(overlayThemeBefore);
  71  | 
  72  |   const input = page.locator('[data-slot="input"]').first();
  73  |   await expect(input).toBeVisible();
  74  |   await expect(input).toHaveCSS('height', '36px');
  75  |   const trigger = page.locator('[data-slot="select-trigger"]:visible').first();
  76  |   await expect(trigger).toHaveCSS('cursor', 'pointer');
  77  |   await trigger.click();
  78  |   const popover = page.locator('.select__popover');
  79  |   await expect(popover).toBeVisible();
  80  |   const isPortaled = await popover.evaluate((element) =>
  81  |     document.body.contains(element) && !element.closest('[data-testid="settings-pane"]'));
  82  |   expect(isPortaled).toBe(true);
  83  |   await expect(page.locator('[data-slot="list-box-item"]').first()).toHaveCSS('cursor', 'pointer');
  84  | });
  85  | 
  86  | test('设置 HeroUI 样式在暗色和窄屏下可用', async ({ page }) => {
  87  |   await page.setViewportSize({ width: 390, height: 844 });
  88  |   await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  89  |   await openDefaultWorkspace(page);
  90  |   await expect(page.locator('html')).toHaveClass(/dark/u);
  91  | 
  92  |   await page.getByRole('button', { name: '设置', exact: true }).click();
  93  |   await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  94  |   await expect(page.getByRole('button', { name: /设置分组/ })).toBeVisible();
> 95  |   await expect(page.getByTestId('settings-page')).toHaveCSS('background-color', 'rgb(29, 31, 34)');
      |                                                   ^ Error: expect(locator).toHaveCSS(expected) failed
  96  | 
  97  |   const trigger = page.locator('[data-slot="select-trigger"]:visible').first();
  98  |   await expect(trigger).toHaveCSS('cursor', 'pointer');
  99  |   await trigger.click();
  100 |   const popover = page.locator('.select__popover');
  101 |   await expect(popover).toBeVisible();
  102 |   await expect(page.locator('[data-slot="list-box-item"]').first()).toBeVisible();
  103 |   expect(await popover.evaluate((element) => !element.closest('[data-testid="settings-pane"]'))).toBe(true);
  104 |   expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  105 | });
  106 | 
  107 | test('设置 CSS chunk 失败后可返回工作区并在手动刷新后重新加载', async ({ page }) => {
  108 |   await openDefaultWorkspace(page);
  109 |   const initialStyles = new Set(await page.evaluate(() =>
  110 |     performance.getEntriesByType('resource')
  111 |       .map((entry) => entry.name)
  112 |       .filter((url) => /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(url))));
  113 |   let featureStylesheetRequests = 0;
  114 |   await page.route('**/static/assets/*.css', async (route) => {
  115 |     if (initialStyles.has(route.request().url())) {
  116 |       await route.continue();
  117 |       return;
  118 |     }
  119 |     featureStylesheetRequests += 1;
  120 |     if (featureStylesheetRequests === 1) {
  121 |       await route.abort('connectionreset');
  122 |       return;
  123 |     }
  124 |     await route.continue();
  125 |   });
  126 | 
  127 |   await page.getByRole('button', { name: '设置', exact: true }).click();
  128 |   await expect(page.getByTestId('设置-load-error')).toBeVisible({ timeout: 10_000 });
  129 |   await expect(page.getByRole('alert')).toContainText('手动刷新页面');
  130 |   await page.getByRole('button', { name: '返回工作区' }).click();
  131 |   await expect(page.getByTestId('settings-pane')).toBeHidden();
  132 | 
  133 |   // A failed stylesheet import is cached with the rejected feature module for this page.
  134 |   await page.reload({ waitUntil: 'domcontentloaded' });
  135 |   await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  136 |   await page.getByRole('button', { name: '设置', exact: true }).click();
  137 |   await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 });
  138 |   expect(featureStylesheetRequests).toBe(2);
  139 | });
  140 | 
  141 | test('设置 chunk 加载期间关闭后，迟到完成不重开面板或抢焦点', async ({ page }) => {
  142 |   await openDefaultWorkspace(page);
  143 |   const held = await holdNextFeatureScript(page);
  144 |   const opener = page.getByRole('button', { name: '设置', exact: true });
  145 |   await opener.click();
  146 |   await held.requestSeen;
  147 |   await expect(page.getByTestId('设置-loading')).toBeVisible();
  148 | 
  149 |   await page.keyboard.press('Escape');
  150 |   const pane = page.getByTestId('settings-pane');
  151 |   await expect(pane).toBeHidden();
  152 |   await expect.poll(() => opener.evaluate((element) => element === document.activeElement)).toBe(true);
  153 | 
  154 |   held.release();
  155 |   await expect(page.getByTestId('settings-page')).toBeAttached({ timeout: 10_000 });
  156 |   await expect(pane).toBeHidden();
  157 |   await expect.poll(() => opener.evaluate((element) => element === document.activeElement)).toBe(true);
  158 | });
  159 | 
  160 | test('设置 chunk 迟到完成时，保留作者在工作区其他位置的焦点', async ({ page }) => {
  161 |   await openDefaultWorkspace(page);
  162 |   const held = await holdNextFeatureScript(page);
  163 |   await page.getByRole('button', { name: '设置', exact: true }).click();
  164 |   await held.requestSeen;
  165 |   await expect(page.getByTestId('设置-loading')).toBeVisible();
  166 | 
  167 |   await page.evaluate(() => {
  168 |     const target = document.createElement('button');
  169 |     target.id = 'fl-settings-focus-target';
  170 |     target.textContent = '焦点测试目标';
  171 |     document.body.append(target);
  172 |     target.focus();
  173 |   });
  174 | 
  175 |   held.release();
  176 |   await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 10_000 });
  177 |   await expect.poll(() => page.locator('#fl-settings-focus-target').evaluate(
  178 |     (element) => element === document.activeElement,
  179 |   )).toBe(true);
  180 | });
  181 | 
  182 | test('设置 chunk 请求失败后返回工作区，作者手动刷新后可重新加载', async ({ page }) => {
  183 |   await openDefaultWorkspace(page);
  184 |   const initialScripts = new Set(await page.evaluate(() =>
  185 |     performance.getEntriesByType('resource')
  186 |       .map((entry) => entry.name)
  187 |       .filter((url) => /\/static\/assets\/[^/]+\.js(?:\?|$)/u.test(url))));
  188 |   let featureRequests = 0;
  189 |   let failedUrl = '';
  190 |   let retryRequests = 0;
  191 |   await page.route('**/static/assets/*.js', async (route) => {
  192 |     if (initialScripts.has(route.request().url())) {
  193 |       await route.continue();
  194 |       return;
  195 |     }
```