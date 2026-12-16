/**
 * F07：把 F04–F06 新引入的每一档文字，用同一把 WCAG 尺子在两个主题下各量一遍。
 *
 * 为什么单开一条而不是加进 `accessibility.spec.ts`：那条量的是文件树标签，
 * 而这几处是这一路前端改进**新换的颜色档**（正文 15px、`--ink-2/--ink-3` 的次级文字、
 * 红/橙状态药丸、技术诊断面板的等宽小字）。"改好看"如果以可读性为代价，只有像素能发现。
 *
 * 门槛由量到的字号决定，不由我希望它是什么决定：11–12px 的小字全按 4.5:1，
 * 大字（≥18.66px）才允许 3:1。
 *
 * 两个坑都是这一条自己踩出来的，写法因此是有意的：
 *  ─ 共用 vault 里不留通用名：这一条跑在浏览器门共用的那台后端上，而 `shell.spec.ts`
 *    会把服务端列出的每个会话标题当正则去点侧栏 —— 标题写成 `对比度样张-1` 这种短名字，
 *    会给它造出第二个匹配，别的规格就红在我留下的那一行上。所以这里是一个带时间戳的
 *    唯一标题，并且一趟测完两个主题（少留一行垃圾，也少一处顺序依赖）。
 *  ─ 样张必须锁"我自己那一格"：`.first()` 在共用列表里可能挑到别的（被选中的）行，
 *    选中行的底是 `--hover-2` 而不是 `--canvas`，同一个 `--ink-3` 会量出 3.9:1 而不是 4.55:1。
 */

import { expect, test, type Locator, type Page } from '@playwright/test';

import { measureContrast } from './contrast';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

async function setTheme(page: Page, theme: 'light' | 'dark') {
  // localStorage 要先有源可写：在 about:blank 上直接 evaluate 会撞 SecurityError。
  await page.goto('/');
  await page.evaluate((value) => localStorage.setItem('storyide.theme.v1', value), theme);
  await page.reload();
}

test('F07 对比度分档：两个主题，每一档都量我自己那一格', async ({ page, request }) => {
  test.setTimeout(180_000);
  // 单独跑这条时项目还没被别的规格认领，初始化弹窗会挡住 `/` 上的第一格。
  await ensureExistingStoryWorkspace(request);
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  await page.setViewportSize({ width: 1440, height: 900 });

  const title = `F07对比度样张-${Date.now()}`;
  const created = await request.post(`/api/agent/sessions?project_id=${project}`, { data: { title } });
  const session = (await created.json()).id as string;
  // 没有可用 provider 时发出去的一回合：会真的失败，而失败那一格正是最需要看得清的。
  const sent = await request.post(`/api/agent/sessions/${session}/messages?project_id=${project}`, {
    data: { request_id: 'f07-contrast-1', content: '这一段该以失败态留在屏幕上。' },
  });
  expect(sent.status() === 202 || sent.ok()).toBe(true);

  const read: Record<string, unknown> = {};
  const failures: string[] = [];

  for (const theme of ['light', 'dark'] as const) {
    await setTheme(page, theme);
    await page.waitForSelector('aside[aria-label="项目与创作任务"]');
    const row = page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: new RegExp(title) });
    await expect(row).toBeVisible();
    await row.click({ force: true });
    await expect(page.locator('li[data-outcome="failed"]')).toBeVisible({ timeout: 60_000 });
    // 技术诊断那一格要展开才有字可读。
    await page.getByRole('button', { name: '更多', exact: true }).click();
    await page.getByRole('menuitem', { name: /技术诊断/ }).click();
    await expect(page.getByTestId('stream-diagnostics')).toBeVisible();

    const samples: [string, Locator][] = [
      // 选择器一律走结构与 testid：`.text-\[11px\]` 这种 Tailwind 任意值类当 CSS 选择器写
      // 是非法转义，querySelectorAll 会直接抛 SyntaxError。
      // 用 :visible 排除「attempt 用量」details 里尚未展开的说明文字；这里量作者当前
      // 看得见的回合状态和气泡正文。
      ['回合状态行（失败的红字 12px）', page.locator('li[data-outcome="failed"] p:visible').last()],
      ['作者气泡正文（15px 于 --inset）', page.locator('li[data-outcome="failed"] p:visible').first()],
      ['技术诊断面板（11px 等宽于 --inset）', page.getByTestId('stream-diagnostics')],
      // 正常态「已连接」只作辅助技术同步信号，不是可视文字，不纳入对比度样本。
      ['侧栏时间读数（11px，--ink-3）', row.locator('.sidebar-copy > span:nth-child(2)')],
      ['侧栏任务标题（13px）', row.locator('.sidebar-copy > span:nth-child(1)')],
    ];

    const perTheme: Record<string, string> = {};
    for (const [label, locator] of samples) {
      await expect(locator).toBeVisible();
      const sample = await measureContrast(locator);
      // 先把每一档量完再判：一上来就抛，后面几档的数就永远拿不到，
      // 记录里只剩"有一条红了"这种没法定位的话。
      const floor = parseFloat(sample.fontSize) >= 18.66 ? 3 : 4.5;
      perTheme[label] = `${sample.fontSize} ${sample.ratio}:1 on ${sample.background}`;
      if (sample.ratio < floor) {
        failures.push(`${theme}｜${label}：${sample.fontSize} ${sample.ratio}:1 < ${floor}:1`);
      }
    }
    read[theme] = perTheme;
  }

  console.log('contrast', JSON.stringify(read, null, 1));
  expect(failures, '不达标的档位').toEqual([]);
});
