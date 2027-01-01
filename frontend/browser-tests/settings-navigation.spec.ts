import { expect, test } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeEach(async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  await page.setViewportSize({ width: 1280, height: 690 });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
});

test('各组独立记住滚动位置，切到未访问的设置从标题开始', async ({ page }) => {
  const nav = page.getByRole('navigation', { name: '设置分组' });
  await nav.getByRole('button', { name: '技能库' }).click();
  const skills = page.getByTestId('skills-settings-panel');
  await expect(skills.getByText('技能目录', { exact: true })).toBeVisible();
  const title = skills.getByRole('heading', { name: '技能库' });
  await expect(title).toBeInViewport();
  const scroll = await title.evaluate(node => {
    for (let p = node.parentElement; p; p = p.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight) {
        p.scrollTop = 270;
        return p.scrollTop;
      }
    }
    return 0;
  });
  expect(scroll).toBeGreaterThan(100);
  await expect(title).not.toBeInViewport();
  await nav.getByRole('button', { name: '项目与工作区' }).click();
  await expect(page.getByLabel('项目名字', { exact: true })).toBeInViewport();
  await nav.getByRole('button', { name: '技能库' }).click();
  await expect(title).not.toBeInViewport();
});

test('由输入区点入模型服务可直达，保留其他设置草稿', async ({ page }) => {
  const nav = page.getByRole('navigation', { name: '设置分组' });
  await nav.getByRole('button', { name: '项目与工作区' }).click();
  const name = page.getByLabel('项目名字', { exact: true });
  await name.fill('还没提交的项目名称');
  await page.getByRole('button', { name: '返回工作区' }).click();
  await page.getByRole('button', { name: /选择模型，当前模型 未配置|打开模型设置/ }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
  await expect(nav.getByRole('button', { name: '模型服务', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await nav.getByRole('button', { name: '项目与工作区' }).click();
  await expect(name).toHaveValue('还没提交的项目名称');
});

test('窄屏技能库标题不被三个操作挤成竖排', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  await page.getByRole('button', { name: /设置分组/ }).click();
  await page.getByRole('option', { name: /技能库$/ }).click();
  const title = page.getByRole('heading', { name: '技能库' });
  await expect(title).toBeVisible();
  expect(await title.evaluate(el => el.clientHeight / parseFloat(getComputedStyle(el).lineHeight))).toBeLessThan(1.1);
});

test('开关滑块跟随真实状态，关闭与开启不只靠颜色区分', async ({ page }) => {
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '外观与排版' }).click();
  const control = page.getByRole('switch', { name: '侧栏默认折叠' });
  const position = () => control.evaluate(node => {
    const root = node.closest('[data-slot="switch"]')!;
    const track = root.querySelector('.switch__control')!.getBoundingClientRect();
    const thumb = root.querySelector('.switch__thumb')!.getBoundingClientRect();
    return Math.sign(thumb.left + thumb.width / 2 - track.left - track.width / 2);
  });
  const original = await control.isChecked();
  await expect.poll(position).toBe(original ? 1 : -1);
  await page.getByText('侧栏默认折叠', { exact: true }).click();
  await expect(control).toBeChecked({ checked: !original });
  await expect.poll(position).toBe(original ? -1 : 1);
});

test('设置分组箭头与文本对齐，最窄布局保留完整的三个授权选项', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  const select = page.getByRole('button', { name: /设置分组/ });
  await expect(select).toBeVisible();
  const offset = await select.evaluate(el => {
    const rect = el.getBoundingClientRect();
    const icon = el.querySelector('.select__indicator')!.getBoundingClientRect();
    return Math.abs(icon.y + icon.height / 2 - rect.y - rect.height / 2);
  });
  expect.soft(offset).toBeLessThan(2);
  await select.click();
  await page.getByRole('option', { name: /对话与默认智能体$/ }).click();
  const modes = page.getByRole('tablist', { name: '新建对话默认授权模式' });
  await expect(modes.getByRole('tab')).toHaveText(['帮我批准', '请求批准', '完全访问权限']);
  const sizes = await modes.getByRole('tab').evaluateAll(tabs => tabs.map(tab => {
    const range = document.createRange();
    range.selectNodeContents(tab);
    return { lines: range.getClientRects().length, overflow: tab.scrollWidth - tab.clientWidth };
  }));
  for (const { lines, overflow } of sizes) {
    expect(lines).toBe(1);
    expect(overflow).toBeLessThanOrEqual(1);
  }
});
