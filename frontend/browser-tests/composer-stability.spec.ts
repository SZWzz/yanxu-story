import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * 输入区不能自己动。
 *
 * 2026-12-12 作者反馈：「首页选择模型的按钮会跳来跳去」。实测那一格宽度跟着文案变
 * （「模型配置读取中…」101px → 「未配置模型」65px），而它右边靠右对齐，于是整格横移
 * 36px；配上真实模型名时位移两百多像素。这条用例把"模型配置晚到时输入区不许挪动"
 * 钉住：位置与宽度都必须稳定。
 */
test.beforeAll(async ({ request }) => {
  await ensureExistingStoryWorkspace(request);
});

test('模型配置晚到时，输入区的模型格不挪位置', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 940 });
  await page.route('**/api/story/model-settings**', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 900));
    await route.fulfill({
      json: {
        scope: 'global',
        provider: 'command-code',
        base_url: 'https://api.commandcode.ai/provider/v1',
        model: 'deepseek/deepseek-v4.1-flash',
        timeout_seconds: 60,
        status: 'ready',
        has_api_key: true,
        context_window: 1000000,
        context_window_source: 'provider',
        reasoning_effort: 'high',
        effective_reasoning_effort: 'high',
        reasoning_effort_fallback: null,
        reasoning_effort_options: [],
        secret_storage: 'process-memory',
      },
    });
  });

  await page.goto('/');
  const summary = page.getByTestId('model-summary');
  await expect(summary).toBeVisible();

  const lefts: number[] = [];
  const widths: number[] = [];
  for (let index = 0; index < 30; index += 1) {
    const box = await summary.boundingBox();
    if (box) {
      lefts.push(Math.round(box.x));
      widths.push(Math.round(box.width));
    }
    await page.waitForTimeout(60);
  }

  expect(lefts.length).toBeGreaterThan(10);
  expect(Math.max(...lefts) - Math.min(...lefts), `模型格横向漂移：${lefts.join(',')}`).toBeLessThanOrEqual(2);
  expect(Math.max(...widths) - Math.min(...widths), `模型格宽度变化：${widths.join(',')}`).toBeLessThanOrEqual(2);
});
