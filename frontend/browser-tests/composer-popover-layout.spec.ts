import { expect, test } from '@playwright/test';
import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';
let backend: IsolatedBackend;
test.beforeAll(async () => {
  backend = await startIsolatedBackend(4791);
  expect((await backend.api.post('/api/agent/sessions?project_id=default', { data: { title: '弹层文字验收' } })).status()).toBe(200);
  for (const name of ['丙示例', '林渡']) expect((await backend.api.post('/api/story/entities?project_id=default', { data: { kind: 'character', name } })).status()).toBe(200);
});
test.afterAll(async () => { await backend?.stop(); });
for (const [width, theme] of [[732, 'light'], [732, 'dark'], [390, 'light'], [390, 'dark']] as const) {
  test(`knowledge ${width}px ${theme} 文字层级与布局一致`, async ({ page }, info) => {
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await page.getByRole('button', { name: /^弹层文字验收/ }).click();
    await page.setViewportSize({ width, height: 836 });
    const trigger = page.getByTestId('pov-status');
    await trigger.click();
    const dialog = page.getByRole('dialog', { name: '选择本次知识范围' });
    await expect(dialog).toBeVisible();
    await expect.poll(() => dialog.evaluate(e => {
      let opacity = 1;
      for (let n: Element | null = e; n; n = n.parentElement) opacity *= Number(getComputedStyle(n).opacity);
      return opacity;
    })).toBe(1);
    await expect(dialog.getByRole('radio', { name: '以丙示例为人物视角' })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`knowledge-${theme}-${width}.png`) });
    const box = (await dialog.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0); expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(box.y).toBeGreaterThanOrEqual(0); expect(box.y + box.height).toBeLessThanOrEqual(836);
    const title = (await dialog.getByText('作者', { exact: true }).boundingBox())!;
    const hint = dialog.getByText('按作者可用资料回答', { exact: true });
    const desc = (await hint.boundingBox())!;
    expect(Math.abs(title.x - desc.x)).toBeLessThanOrEqual(1);
    expect(desc.y - title.y - title.height).toBeGreaterThanOrEqual(2);
    expect(desc.y - title.y - title.height).toBeLessThanOrEqual(8);
    expect(await hint.evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
    await expect(dialog.getByRole('searchbox', { name: '搜索人物视角' })).toBeFocused();
    await page.keyboard.press('Escape'); await expect(dialog).toBeHidden();
    await expect(trigger).toBeFocused();
  });
}
