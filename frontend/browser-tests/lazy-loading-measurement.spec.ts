import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { gzipSync } from 'node:zlib';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

type AssetRequest = {
  requestId: string;
  url: string;
  contentEncoding?: string;
  contentLength?: string;
  encodedDataLength?: number;
};

function assetSet(rows: Map<string, AssetRequest>, urls?: Set<string>): AssetRequest[] {
  const unique = new Map<string, AssetRequest>();
  for (const row of rows.values()) {
    if (urls && !urls.has(row.url)) continue;
    unique.set(row.url, row);
  }
  return [...unique.values()].sort((left, right) => left.url.localeCompare(right.url));
}

function assetSizes(rows: AssetRequest[]) {
  return rows.map((row) => {
    const pathname = new URL(row.url).pathname;
    const relative = pathname.replace(/^\/static\//u, '');
    const bytes = readFileSync(join(process.cwd(), 'dist', relative));
    return {
      url: pathname,
      rawBytes: bytes.length,
      gzipBytesLevel9: gzipSync(bytes, { level: 9 }).length,
      browserEncodedBytes: row.encodedDataLength ?? null,
      contentLength: row.contentLength ?? null,
      contentEncoding: row.contentEncoding ?? 'identity/absent',
    };
  });
}

async function observeAssets(context: BrowserContext, page: Page) {
  const requests = new Map<string, AssetRequest>();
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  cdp.on('Network.requestWillBeSent', (event) => {
    if (!/\/static\/assets\/[^/]+\.(?:js|css)(?:\?|$)/u.test(event.request.url)) return;
    requests.set(event.requestId, { requestId: event.requestId, url: event.request.url });
  });
  cdp.on('Network.responseReceived', (event) => {
    const row = requests.get(event.requestId);
    if (!row) return;
    const headers = Object.fromEntries(
      Object.entries(event.response.headers).map(([key, value]) => [key.toLowerCase(), String(value)]),
    );
    row.contentEncoding = headers['content-encoding'];
    row.contentLength = headers['content-length'];
  });
  cdp.on('Network.loadingFinished', (event) => {
    const row = requests.get(event.requestId);
    if (row) row.encodedDataLength = event.encodedDataLength;
  });
  return { requests, cdp };
}

async function openMeasure(
  requests: Map<string, AssetRequest>,
  before: () => Promise<void>,
  ready: () => Promise<void>,
) {
  const previous = new Set(assetSet(requests).map((row) => row.url));
  const startedAt = Date.now();
  await before();
  await ready();
  const elapsedMs = Date.now() - startedAt;
  const addedUrls = new Set(assetSet(requests).map((row) => row.url).filter((url) => !previous.has(url)));
  return { elapsedMs, assets: assetSizes(assetSet(requests, addedUrls)) };
}

test('FL00/FL08 production cold-start, first-open and repeat-open measurements', async ({ browser, request }) => {
  const config = await (await request.get('/api/config')).json() as { story: { projectId: string } };
  const samples: Array<Record<string, unknown>> = [];

  for (let run = 1; run <= 3; run += 1) {
    const title = `FL00 冷启动样本 ${run}`;
    const created = await request.post(`/api/agent/sessions?project_id=${encodeURIComponent(config.story.projectId)}`, {
      data: { title },
    });
    expect(created.status()).toBe(200);

    const context = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const page = await context.newPage();
    await page.addInitScript(() => {
      const target = window as Window & { __flLcp?: number | null };
      target.__flLcp = null;
      if (typeof PerformanceObserver === 'undefined') return;
      const observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) target.__flLcp = entry.startTime;
      });
      observer.observe({ type: 'largest-contentful-paint', buffered: true });
    });
    const { requests, cdp } = await observeAssets(context, page);
    const navigationStartedAt = Date.now();
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });

    const collapsedToggle = page.getByRole('button', { name: '展开任务侧栏' });
    if (await collapsedToggle.isVisible().catch(() => false)) await collapsedToggle.click();
    const taskRail = page.getByRole('navigation', { name: '当前项目的创作任务' });
    const task = taskRail.getByRole('button', { name: new RegExp(title) });
    await expect(task).toBeVisible({ timeout: 10_000 });
    await task.click();
    const composer = page.locator('textarea:visible').first();
    await expect(composer).toBeEditable({ timeout: 10_000 });
    await composer.fill(`冷启动样本 ${run}`);
    const taskReadyMs = Date.now() - navigationStartedAt;
    const lcpMs = await page.evaluate(() => (window as Window & { __flLcp?: number | null }).__flLcp ?? null);
    const initialAssets = assetSizes(assetSet(requests));
    expect(initialAssets.some((asset) =>
      /\/(?:SettingsPage|DocumentDock|MarkdownEditor|StoryGraphWorkspace|StoryPanel|BlueprintWorkspace|DeliveryPanel|TaskContextPanel|story)-[^/]+\.js(?:\?|$)/u
        .test(asset.url))).toBe(false);

    const settingsFirst = await openMeasure(
      requests,
      async () => { await page.getByRole('button', { name: '设置', exact: true }).click(); },
      async () => { await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    await page.getByRole('button', { name: '返回工作区' }).click();
    await expect(page.getByTestId('settings-page')).toBeHidden();
    const settingsRepeat = await openMeasure(
      requests,
      async () => { await page.getByRole('button', { name: '设置', exact: true }).click(); },
      async () => { await expect(page.getByTestId('settings-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    expect(settingsFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(settingsFirst.assets.some((asset) => asset.url.endsWith('.css'))).toBe(true);
    expect(settingsRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);
    expect(settingsRepeat.assets.some((asset) => asset.url.endsWith('.css'))).toBe(false);
    await page.getByRole('button', { name: '返回工作区' }).click();

    const documentFirst = await openMeasure(
      requests,
      async () => { await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click(); },
      async () => { await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible({ timeout: 10_000 }); },
    );
    await page.getByRole('button', { name: '收起文稿工作区' }).click();
    await expect(page.getByRole('region', { name: '文稿工作区' })).toBeHidden();
    const documentRepeat = await openMeasure(
      requests,
      async () => { await page.getByTestId('app-nav-rail').getByRole('button', { name: '文稿', exact: true }).click(); },
      async () => { await expect(page.getByRole('tree', { name: '项目文件' })).toBeVisible({ timeout: 10_000 }); },
    );
    expect(documentFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(documentRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);
    await page.getByRole('button', { name: '收起文稿工作区' }).click();

    const taskContextFirst = await openMeasure(
      requests,
      async () => {
        await page.getByRole('button', { name: '更多', exact: true }).click();
        await page.getByRole('menuitem', { name: '多目标任务' }).click();
      },
      async () => { await expect(page.getByRole('region', { name: '多目标任务' })).toBeVisible({ timeout: 10_000 }); },
    );
    await page.getByRole('button', { name: '更多', exact: true }).click();
    await page.getByRole('menuitem', { name: '收起多目标任务' }).click();
    await expect(page.getByRole('region', { name: '多目标任务' })).toBeHidden();
    const taskContextRepeat = await openMeasure(
      requests,
      async () => {
        await page.getByRole('button', { name: '更多', exact: true }).click();
        await page.getByRole('menuitem', { name: '多目标任务' }).click();
      },
      async () => { await expect(page.getByRole('region', { name: '多目标任务' })).toBeVisible({ timeout: 10_000 }); },
    );
    expect(taskContextFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(taskContextRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);

    const workspaceNav = page.getByRole('navigation', { name: '项目内容' });
    const graphFirst = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '图谱' }).click(); },
      async () => { await expect(page.getByRole('region', { name: '图谱工作面' }).getByRole('radiogroup', { name: '图谱范围' })).toBeVisible({ timeout: 10_000 }); },
    );
    const storyFirst = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '故事资料' }).click(); },
      async () => { await expect(page.getByTestId('story-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    await expect(page.getByRole('region', { name: '图谱工作面' })).toHaveCount(0);
    const graphRepeat = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '图谱' }).click(); },
      async () => { await expect(page.getByRole('region', { name: '图谱工作面' }).getByRole('radiogroup', { name: '图谱范围' })).toBeVisible({ timeout: 10_000 }); },
    );
    expect(graphFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(graphFirst.assets.some((asset) => asset.url.endsWith('.css'))).toBe(true);
    expect(graphRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);
    expect(graphRepeat.assets.some((asset) => asset.url.endsWith('.css'))).toBe(false);

    const blueprintFirst = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '蓝图', exact: true }).click(); },
      async () => { await expect(page.getByTestId('blueprint-workspace')).toBeVisible({ timeout: 10_000 }); },
    );
    const deliveryFirst = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '交付', exact: true }).click(); },
      async () => { await expect(page.getByTestId('delivery-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    const storyRepeat = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '故事资料' }).click(); },
      async () => { await expect(page.getByTestId('story-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    const blueprintRepeat = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '蓝图', exact: true }).click(); },
      async () => { await expect(page.getByTestId('blueprint-workspace')).toBeVisible({ timeout: 10_000 }); },
    );
    const deliveryRepeat = await openMeasure(
      requests,
      async () => { await workspaceNav.getByRole('button', { name: '交付', exact: true }).click(); },
      async () => { await expect(page.getByTestId('delivery-panel')).toBeVisible({ timeout: 10_000 }); },
    );
    expect(storyFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(storyRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);
    expect(blueprintFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(blueprintRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);
    expect(deliveryFirst.assets.some((asset) => asset.url.endsWith('.js'))).toBe(true);
    expect(deliveryRepeat.assets.some((asset) => asset.url.endsWith('.js'))).toBe(false);

    samples.push({
      run,
      taskReadyMs,
      lcpMs,
      initialAssets,
      features: {
        settings: { first: settingsFirst, repeat: settingsRepeat },
        documents: { first: documentFirst, repeat: documentRepeat },
        graph: { first: graphFirst, repeat: graphRepeat },
        taskContext: { first: taskContextFirst, repeat: taskContextRepeat },
        story: { first: storyFirst, repeat: storyRepeat },
        blueprint: { first: blueprintFirst, repeat: blueprintRepeat },
        delivery: { first: deliveryFirst, repeat: deliveryRepeat },
      },
    });
    await cdp.detach();
    await context.close();
  }

  console.log(`[lazy-measurement] ${JSON.stringify({
    browser: browser.browserType().name(),
    node: process.version,
    viewport: '1600x900',
    staticContentEncoding: 'captured per response',
    samples,
  })}`);
});
