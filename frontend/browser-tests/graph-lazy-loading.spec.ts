import { expect, test, type Page } from '@playwright/test';

async function openDefaultWorkspace(page: Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
}

test('图谱未打开时不取图谱 CSS，首次进入等样式后才挂载画布', async ({ page }) => {
  await openDefaultWorkspace(page);
  const initialStyles = new Set(await page.evaluate(() =>
    performance.getEntriesByType('resource')
      .map((entry) => entry.name)
      .filter((url) => /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(url))));
  const stylesheetRequest = page.waitForRequest((request) =>
    /\/static\/assets\/[^/]+\.css(?:\?|$)/u.test(request.url()) && !initialStyles.has(request.url()),
  { timeout: 10_000 });
  let releaseStyles!: () => void;
  const stylesGate = new Promise<void>((resolve) => { releaseStyles = resolve; });
  await page.route('**/static/assets/*.css', async (route) => {
    if (initialStyles.has(route.request().url())) {
      await route.continue();
      return;
    }
    await stylesGate;
    await route.continue();
  });

  await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '图谱' }).click();
  await stylesheetRequest;
  try {
    await expect(page.getByTestId('图谱-loading')).toBeVisible();
    await expect(page.getByRole('region', { name: '图谱工作面' })).toHaveCount(0);
  } finally {
    releaseStyles();
  }

  const graph = page.getByRole('region', { name: '图谱工作面' });
  await expect(graph.getByRole('radiogroup', { name: '图谱范围' })).toBeVisible({ timeout: 10_000 });
  const flow = graph.locator('.react-flow').first();
  await expect(flow).toBeVisible();
  const xyflowStroke = await flow.evaluate((element) =>
    getComputedStyle(element).getPropertyValue('--xy-edge-stroke-default').trim());
  expect(xyflowStroke).not.toBe('');
});

test('图谱在暗色窄屏下可用，刷新后恢复工作区', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => localStorage.setItem('storyide.theme.v1', 'dark'));
  await openDefaultWorkspace(page);
  await expect(page.locator('html')).toHaveClass(/dark/u);

  const graphNav = page.getByRole('navigation', { name: '项目内容' });
  await graphNav.getByRole('button', { name: '图谱' }).click();
  const graph = page.getByRole('region', { name: '图谱工作面' });
  await expect(graph.getByRole('radiogroup', { name: '图谱范围' })).toBeVisible({ timeout: 10_000 });
  await expect(graph.locator('.react-flow').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect.poll(() => page.evaluate(() => localStorage.getItem('storyide:workspace-location')))
    .toContain('"section":"graph"');

  await page.reload({ waitUntil: 'domcontentloaded' });
  const restoredGraph = page.getByRole('region', { name: '图谱工作面' });
  await expect(restoredGraph.getByRole('radiogroup', { name: '图谱范围' })).toBeVisible({ timeout: 15_000 });
  await expect(restoredGraph.locator('.react-flow').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
