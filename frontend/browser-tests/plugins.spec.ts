import { expect, test } from '@playwright/test';
import { join } from 'node:path';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * The install path end to end: signed package → trust prompt → subprocess → HTTP proxy.
 * The vault (and its plugin trust store) is the throwaway one from playwright.config.ts.
 */

const PACKAGE = join(process.cwd(), '..', 'plugins', 'contrib', 'note_stats-1.0.0.yxplugin');

test('installs a signed plugin from Settings and serves its route without a restart', async ({
  page,
  request,
}) => {
  test.setTimeout(90_000);
  await ensureExistingStoryWorkspace(request);
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: '插件', exact: true }).click();

  await page.getByLabel('选择插件包').setInputFiles(PACKAGE);
  const review = page.getByTestId('plugin-install-review');
  await expect(review).toBeVisible();
  await expect(review).toContainText('Note Statistics');
  await expect(page.getByTestId('plugin-fingerprint')).toContainText('sha256:');

  await page.getByRole('button', { name: /^(信任并安装|安装)$/ }).click();
  const row = page.getByTestId('plugin-row');
  await expect(row).toContainText('note_stats');
  await expect(row).toContainText('已启用');

  // The route is proxied into the sandboxed plugin process, no app restart involved.
  const calculated = await request.get('/api/plugins/note_stats/calculate?content=hello%20world');
  expect(calculated.ok()).toBeTruthy();
  expect(await calculated.json()).toMatchObject({ enabled: true });

  await page.getByRole('button', { name: '卸载 Note Statistics' }).click();
  await page.getByRole('button', { name: '确认卸载' }).click();
  await expect(page.getByTestId('plugin-row')).toHaveCount(0);

  const gone = await request.get('/api/plugins/note_stats/calculate?content=hello');
  expect(gone.status()).toBe(404);
});
