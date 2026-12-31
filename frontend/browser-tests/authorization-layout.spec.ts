import { expect, test } from '@playwright/test';
import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

let backend: IsolatedBackend;
const options = [
  ['请求批准', '修改前先问你。涉及删除等高风险操作时，会单独请你确认。'],
  ['帮我批准', '新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。'],
  ['完全访问权限', '助手可以直接使用所有可用工具，包括改稿和删除内容。Yanxu Story 的安全限制仍然有效。'],
];
test.beforeAll(async () => {
  backend = await startIsolatedBackend(4790);
  expect((await backend.api.post('/api/agent/sessions?project_id=default', { data: { title: '授权排版验收' } })).status()).toBe(200);
});
test.afterAll(async () => { await backend?.stop(); });

for (const [width, theme] of [[732, 'light'], [732, 'dark'], [390, 'light'], [390, 'dark']] as const) {
  test(`授权模式 ${width}px ${theme} 标题说明同列、行距舒展且不越界`, async ({ page }, info) => {
    await page.goto(backend.origin);
    await expect(page.getByTestId('workspace-status')).toBeVisible();
    await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await page.getByRole('button', { name: /^授权排版验收/ }).click();
    await page.setViewportSize({ width, height: 836 });
    await page.getByTestId('authorization-mode-trigger').click();
    const dialog = page.getByRole('dialog', { name: '授权模式' });
    await expect(dialog).toBeVisible();
    await expect.poll(() => dialog.evaluate(e => {
      let opacity = 1;
      for (let node: Element | null = e; node; node = node.parentElement) opacity *= Number(getComputedStyle(node).opacity);
      return opacity;
    })).toBe(1);
    await page.screenshot({ path: info.outputPath(`authorization-${theme}-${width}.png`) });
    const bounds = (await dialog.boundingBox())!;
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
    const geometry = [];
    let previousBottom = (await dialog.getByRole('heading', { name: '授权模式', exact: true }).boundingBox())!.y
      + (await dialog.getByRole('heading', { name: '授权模式', exact: true }).boundingBox())!.height;
    for (const [label, hint] of options) {
      const title = dialog.getByText(label, { exact: true });
      const description = dialog.getByText(hint, { exact: true });
      const a = (await title.boundingBox())!;
      const b = (await description.boundingBox())!;
      geometry.push({ label, title: a, description: b });
      expect(a.y - previousBottom, `${label} 前不留大片空白`).toBeLessThanOrEqual(32);
      previousBottom = b.y + b.height;
      expect(Math.abs(a.x - b.x), `${label} 的说明与标题左对齐`).toBeLessThanOrEqual(1);
      expect(b.y - (a.y + a.height), `${label} 的标题说明间距`).toBeGreaterThanOrEqual(2);
      expect(b.y - (a.y + a.height)).toBeLessThanOrEqual(8);
      expect(b.width).toBeGreaterThan(220);
      expect(await description.evaluate(e => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(13);
      const contrast = await description.evaluate(e => {
        const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
        const context = canvas.getContext('2d')!;
        const row = e.closest('[data-slot="radio"]')!;
        let surface = '';
        for (let node: Element | null = row; node; node = node.parentElement) {
          context.clearRect(0, 0, 1, 1); context.fillStyle = getComputedStyle(node).backgroundColor; context.fillRect(0, 0, 1, 1);
          if (context.getImageData(0, 0, 1, 1).data[3] === 255) { surface = getComputedStyle(node).backgroundColor; break; }
        }
        const luminance = [getComputedStyle(e).color, surface].map(color => {
          context.clearRect(0, 0, 1, 1); context.fillStyle = color; context.fillRect(0, 0, 1, 1);
          const channels = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3).map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
          return channels[0] * .2126 + channels[1] * .7152 + channels[2] * .0722;
        });
        return (Math.max(...luminance) + .05) / (Math.min(...luminance) + .05);
      });
      expect(contrast, `${label} 说明对比度`).toBeGreaterThanOrEqual(4.5);
    }
    await info.attach('text-geometry', { body: JSON.stringify(geometry, null, 2), contentType: 'application/json' });
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId('authorization-mode-trigger')).toBeFocused();
  });
}
