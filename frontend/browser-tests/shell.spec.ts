import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeEach(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test('启动脚本加载失败时仍能重新打开工作区', async ({ page }) => {
  const entry = /\/static\/assets\/index-[^/]+\.js$/;
  await page.route(entry, route => route.abort('failed'));
  await page.goto('/');
  const reload = page.getByRole('link', { name: '重新加载工作区' });
  await expect(reload).toBeVisible({ timeout: 8000 });
  await page.unroute(entry);
  await reload.click();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await expect(reload).toHaveCount(0);
});

test('the built bundle boots against the real backend', async ({ page, request }) => {
  // Exercise pagination in this test itself, rather than depending on earlier specs.
  for (let i = 0; i < 22; i += 1) {
    const response = await request.post('/api/agent/sessions?project_id=default', { data: { title: `Shell 分页 ${Date.now()}-${i}` } });
    expect(response.status()).toBe(200);
  }
  const failures: string[] = [];
  page.on('requestfailed', (request) => failures.push(`failed ${request.url()}`));
  page.on('response', (response) => {
    if (response.status() >= 400) failures.push(`${response.status()} ${response.url()}`);
  });

  await page.goto('/');

  // Placeholders must be replaced by the server, never shipped to the browser.
  await expect(page.locator('#root')).toHaveAttribute('data-app-version', /^(?!__APP_VERSION__).+$/);
  await expect(page.locator('title')).not.toHaveText('__APP_NAME__');

  // The status line can only come from a real /api/config round trip.
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  // 首屏 101 之后，没选任务时页头没有 h1（任务名就是标题），所以这里量的是
  // “没有落到失败页”，而不是“有一个 h1 且它不是某句话”。
  await expect(page.getByRole('heading', { level: 1, name: '暂时打不开工作区' })).toHaveCount(0);

  // The task rail is fed by GET /api/agent/sessions: whatever the server lists is
  // what shows, and nothing invented is in the difference. (T14 superseded the
  // "fresh vault is empty" version of this check, because sessions now accumulate
  // in the run's own throwaway vault.)
  const listed = await (await request.get('/api/agent/sessions?project_id=default')).json();
  const rail = page.getByRole('navigation', { name: '当前项目的创作任务' });
  // The shared throwaway vault can contain more than the first page of sessions.
  await expect(rail.getByRole('listitem').first()).toBeVisible();
  while (await rail.getByRole('button', { name: '加载更多', exact: true }).isVisible()) {
    const more = rail.getByRole('button', { name: '加载更多', exact: true });
    const before = await rail.getByRole('listitem').count();
    await more.click();
    await expect.poll(async () => await rail.getByRole('listitem').count() > before || await more.count() === 0).toBe(true);
  }
  const titles = new Map<string, number>();
  for (const session of listed.sessions) {
    titles.set(session.title, (titles.get(session.title) ?? 0) + 1);
  }
  for (const [title, count] of titles) {
    const matches = rail.getByTestId('sidebar-task-select').getByTitle(title, { exact: true });
    expect(await matches.count()).toBeGreaterThanOrEqual(count);
    for (const match of await matches.all()) await expect(match).toBeVisible();
  }
  expect(await page.locator('text=/第一章|3\\/10/').count()).toBe(0);

  // With no task open the composer is blocked *and says why*; the T14 placeholder
  // notice must be gone, because the turn path is real now.
  await expect(page.getByRole('button', { name: '发送' })).toBeDisabled();
  await expect(page.getByRole('textbox', { name: '创作要求' })).toBeVisible();
  await expect(page.getByText(/T14 接入/)).toHaveCount(0);

  expect(failures).toEqual([]);
});

test('the document panel opens, resizes by keyboard and closes', async ({ page }) => {
  await page.goto('/');

  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeHidden();
  await page.getByRole('button', { name: '打开文稿' }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeVisible();

  const separator = page.getByRole('separator', { name: '调整文稿工作区宽度' });
  await expect(separator).toBeVisible();
  const before = Number(await separator.getAttribute('aria-valuenow'));
  await separator.focus();
  await separator.press('ArrowLeft');
  const after = Number(await separator.getAttribute('aria-valuenow'));
  expect(after).toBeGreaterThan(before);

  await page.getByRole('button', { name: '收起文稿工作区' }).click();
  await expect(page.getByRole('region', { name: '文稿工作区' })).toBeHidden();
});

test('the backend reports the UI as built once the bundle exists', async ({ request }) => {
  const health = await request.get('/health');
  expect(health.status()).toBe(200);
  expect((await health.json()).ui.built).toBe(true);
});

test('hashed assets are served from the mounted static root', async ({ page, request }) => {
  await page.goto('/');
  const src = await page.locator('script[src*="/static/"]').first().getAttribute('src');
  expect(src, 'Vite must emit /static/ asset URLs to match the backend mount').toBeTruthy();

  const asset = await request.get(src!);
  expect(asset.status()).toBe(200);
  expect(asset.headers()['content-type']).toContain('javascript');
});

test('every brand URL the entry document names is actually served', async ({ page, request }) => {
  // `tests/test_032_branding.py` reads the bytes of index.html and dist/index.html; this
  // is the other half — that those URLs resolve against the running server. A favicon
  // href that 404s is invisible to every other gate here, and the tab just shows a
  // generic globe.
  await page.goto('/');
  const hrefs = await page
    .locator('link[rel="icon"], link[rel="apple-touch-icon"], link[rel="manifest"]')
    .evaluateAll((nodes) => nodes.map((node) => (node as HTMLLinkElement).href));
  expect(hrefs.length, '入口文档没有声明任何图标/清单').toBeGreaterThanOrEqual(4);

  const types: Record<string, string> = {
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    // Starlette's static mount maps .json to plain `application/json`, not the
    // `application/manifest+json` the spec prefers; Chromium accepts either.
    '.json': 'application/json',
  };
  for (const href of new Set(hrefs)) {
    const path = new URL(href).pathname;
    const response = await request.get(path);
    expect(response.status(), `${path} 服务不到`).toBe(200);
    const extension = path.slice(path.lastIndexOf('.'));
    expect(response.headers()['content-type'], `${path} 的类型`).toContain(types[extension] ?? 'text/plain');
  }

  const manifest = await (await request.get('/static/manifest.json')).json();
  expect(manifest.short_name).toBe('Yanxu Story');
  expect(manifest.theme_color).toBe('#5757C3');
  expect(manifest.icons.map((icon: { src: string }) => icon.src)).toContain('/static/icon-512.png');
});
