import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';

test('首次启动在小屏完成，创建已落盘但回执中断时只核对一次', async ({ page }, info) => {
  test.setTimeout(60_000);
  const backend = await startIsolatedBackend(49767, {}, 'backend.main:app', { ensureWorkspace: false });
  try {
    const writes: number[] = [];
    await page.route(/\/api\/story\/projects(?:\/[^/?]+\/claim)?(?:\?.*)?$/, async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      const actual = await route.fetch();
      writes.push(actual.status());
      await route.fulfill({ status: 503, json: { detail: 'temporary interruption' } });
    });
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto(backend.origin);
    const dialog = page.getByRole('dialog', { name: '初始化砚叙' });
    const steps = dialog.getByRole('list', { name: '初始化进度' });
    await expect(steps).toContainText('可选');
    await expect(dialog.getByRole('button', { name: '使用此位置' })).toBeInViewport({ ratio: 1 });
    const fits = async () => {
      expect(await dialog.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
      expect(await steps.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    };
    await fits();
    await dialog.getByRole('button', { name: '使用此位置' }).click();
    await expect(dialog.getByRole('heading', { name: '给作品起个名字' })).toBeVisible();
    const name = dialog.getByRole('textbox', { name: '作品名称' });
    await expect(name).toBeFocused();
    await name.fill('灯下手记');
    await dialog.getByLabel('作品简介（选填）').fill('她记下了远处的船名。');
    await fits();
    await page.screenshot({ path: info.outputPath('welcome-short.png'), animations: 'disabled' });
    await dialog.getByRole('button', { name: /^(创建作品|保存名称)并继续$/ }).click();
    const check = dialog.getByRole('button', { name: '核对作品列表' });
    await expect(check).toBeInViewport({ ratio: 1 });
    await check.click();
    await expect(dialog.getByRole('heading', { name: '需要 AI 协作吗？' })).toBeVisible();
    await fits();
    await dialog.getByRole('button', { name: '先自己写，进入创作' }).click();
    await expect(dialog).toHaveCount(0);
    expect(writes).toEqual([200]);
    const catalog = await (await backend.api.get('/api/story/projects')).json();
    expect(catalog.projects).toMatchObject([{ name: '灯下手记', description: '她记下了远处的船名。' }]);
    await page.reload();
    await expect(page).toHaveTitle(/灯下手记/);
    await expect(dialog).toHaveCount(0);
  } finally {
    await backend.stop();
  }
});
