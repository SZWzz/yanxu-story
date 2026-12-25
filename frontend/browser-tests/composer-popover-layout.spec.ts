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
  for (const kind of ['knowledge', 'reference'] as const) {
    test(`${kind} ${width}px ${theme} 文字层级与布局一致`, async ({ page }, info) => {
      await page.goto(backend.origin);
      await expect(page.getByTestId('workspace-status')).toBeVisible();
      await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
      await page.reload();
      await page.getByRole('button', { name: /^弹层文字验收/ }).click();
      await page.setViewportSize({ width, height: 836 });
      const trigger = page.getByTestId(kind === 'knowledge' ? 'pov-status' : 'reference-panel-toggle');
      await trigger.click();
      const dialog = page.getByRole('dialog', { name: kind === 'knowledge' ? '选择本次知识范围' : '本次参考资料详情' });
      await expect(dialog).toBeVisible();
      await expect.poll(() => dialog.evaluate(e => {
        let opacity = 1;
        for (let n: Element | null = e; n; n = n.parentElement) opacity *= Number(getComputedStyle(n).opacity);
        return opacity;
      })).toBe(1);
      if (kind === 'knowledge') await expect(dialog.getByRole('radio', { name: '以丙示例为人物视角' })).toBeVisible();
      else await expect(dialog.getByTestId('reference-progress-story')).toBeVisible();
      await page.screenshot({ path: info.outputPath(`${kind}-${theme}-${width}.png`) });
      const box = (await dialog.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0); expect(box.x + box.width).toBeLessThanOrEqual(width);
      expect(box.y).toBeGreaterThanOrEqual(0); expect(box.y + box.height).toBeLessThanOrEqual(836);
      if (kind === 'knowledge') {
        const title = (await dialog.getByText('作者', { exact: true }).boundingBox())!;
        const hint = dialog.getByText('按作者可用资料回答', { exact: true });
        const desc = (await hint.boundingBox())!;
        expect(Math.abs(title.x - desc.x)).toBeLessThanOrEqual(1);
        expect(desc.y - title.y - title.height).toBeGreaterThanOrEqual(2);
        expect(desc.y - title.y - title.height).toBeLessThanOrEqual(8);
        expect(await hint.evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
        await expect(dialog.getByRole('searchbox', { name: '搜索人物视角' })).toBeFocused();
      } else {
        const intro = dialog.getByText('这些资料会和消息一起发给 Agent，帮助它了解故事背景。', { exact: true });
        expect(await intro.evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
        const control = dialog.getByTestId('reference-progress-story');
        expect(await control.locator('[data-slot="select-value"]').evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
        const label = dialog.locator('[data-slot="label"]').filter({ hasText: '故事进度' });
        expect(await label.evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
        const a = (await label.boundingBox())!, b = (await control.boundingBox())!;
        expect(Math.abs(a.x - b.x)).toBeLessThanOrEqual(1);
        expect(b.y - a.y - a.height).toBeGreaterThanOrEqual(2);
        await control.click();
        const list = page.getByRole('listbox', { name: '故事进度选项' });
        await expect(list.getByRole('option', { name: '不限定故事进度' })).toBeVisible();
        const optionsBox = (await list.boundingBox())!;
        expect(optionsBox.x).toBeGreaterThanOrEqual(0); expect(optionsBox.x + optionsBox.width).toBeLessThanOrEqual(width);
        expect(await list.getByRole('option', { name: '不限定故事进度' }).evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBe(14);
        await page.keyboard.press('Escape'); await expect(list).toBeHidden();
        await expect(dialog).toBeVisible();
      }
      await page.keyboard.press('Escape'); await expect(dialog).toBeHidden();
      await expect(trigger).toBeFocused();
    });
  }
}
