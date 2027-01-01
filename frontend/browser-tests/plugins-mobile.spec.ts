import { expect, test } from '@playwright/test';
import { join } from 'node:path';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

const content = join(process.cwd(), '..', 'plugins', 'contrib', 'genre_short_commercial-1.0.0.yxplugin');

test('小屏插件入口同排，权限摘要不会留下单独一字', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  await page.goto('/');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '插件', exact: true }).click();
  await expect(page.getByTestId('plugins-empty')).toBeVisible();
  await page.setViewportSize({ width: 320, height: 640 });
  const actions = ['发现插件', '安装插件', '刷新列表'];
  const positions = await Promise.all(actions.map(name => page.getByRole('button', { name, exact: true })
    .evaluate(element => Math.round(element.getBoundingClientRect().top))));
  expect.soft(new Set(positions).size).toBe(1);
  await expect.soft(page.getByTestId('plugins-empty')).not.toContainText('右上角');
  try {
    await page.getByLabel('选择插件包').setInputFiles(content);
    const review = page.getByTestId('plugin-install-review');
    await review.getByRole('button', { name: /^(信任并安装|安装)$/ }).click();
    const summary = page.getByLabel('女频商业短篇生产包 权限与来源');
    await expect(summary).toBeVisible();
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 780 });
      const lines = await summary.evaluate(el => {
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const label = '无额外权限';
        while (walker.nextNode()) {
          const start = walker.currentNode.textContent?.indexOf(label) ?? -1;
          if (start < 0) continue;
          const range = document.createRange();
          range.setStart(walker.currentNode, start);
          range.setEnd(walker.currentNode, start + label.length);
          return range.getClientRects().length;
        }
        return 0;
      });
      expect.soft(lines).toBe(1);
      expect(await summary.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    }
  } finally {
    await request.delete('/api/plugins/genre_short_commercial');
  }
});
