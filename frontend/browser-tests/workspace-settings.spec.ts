import { expect, test, type Page } from '@playwright/test';
import { isAbsolute } from 'node:path';

/**
 * 设置里的「工作区」分组（EDP01/EDP05）。
 *
 * 浏览器版没有 Electron 桥：它必须显示后端报告的真实位置，并且**不给**一个按了没反应
 * 的「更改位置」按钮，而是说明位置由 `NOTES_DIR` / `config.yaml` 决定。
 */

async function openWorkspaceGroup(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: '项目与工作区', exact: true })
    .click();
  await expect(page.getByTestId('workspace-panel')).toBeVisible();
}

test('工作区分组显示后端报告的位置，并不冒充桌面版', async ({ page, request }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const config = await (await request.get('/api/config')).json();
  expect(typeof config.workspaceRoot).toBe('string');
  expect(isAbsolute(config.workspaceRoot)).toBe(true);

  await openWorkspaceGroup(page);

  await expect(page.getByTestId('workspace-root')).toHaveText(config.workspaceRoot);
  await expect(page.getByTestId('workspace-browser-note')).toBeVisible();
  await expect(page.getByTestId('workspace-switch')).toHaveCount(0);
  await expect(page.getByText(/更换位置不会移动旧数据/)).toBeVisible();
});

test('窄窗口里工作区分组可达且不横向溢出', async ({ page, request }) => {
  const config = await (await request.get('/api/config')).json();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();

  // 窄屏下分组是一个下拉；用键盘打开并选择，验证可达性。
  const picker = page.getByRole('button', { name: /设置分组/ });
  await picker.focus();
  await page.keyboard.press('Enter');
  await page.getByRole('option', { name: /项目与工作区/ }).click();

  const panel = page.getByTestId('workspace-panel');
  await expect(panel).toBeVisible();
  await expect(page.getByTestId('workspace-root')).toHaveText(config.workspaceRoot);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
