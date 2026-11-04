import { expect, type Page } from '@playwright/test';

export async function openStoryPanel(page: Page): Promise<void> {
  await page.getByRole('button', { name: '故事资料' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
}

export async function openAdvancedMaterialDetails(page: Page): Promise<void> {
  const details = page.getByTestId('material-advanced-settings');
  if (await details.getAttribute('open') === null) {
    await details.locator('summary').click();
  }
  await expect(details.locator(':scope > div')).toBeVisible();
}

/**
 * 窄屏单栏时回资料库列表的动作；桌面两栏常驻，这个按钮在但点了只是关掉详情。
 *
 * 一个名字只在这里写一次：以前四个 call site 各写一遍标签，改名时漏一个也不会有人发现。
 */
export async function returnToMaterialLibrary(page: Page): Promise<void> {
  const back = page.getByRole('button', { name: '返回资料库' });
  if (await back.isVisible().catch(() => false)) await back.click();
}

/**
 * 换面（Figma 204 里没有标签条）：点名字后面那颗「切换资料面」，再点菜单里的那一面。
 *
 * 菜单里六条面都在，「高级资料」只是低层三面的组标题。
 */
export async function selectStoryFace(page: Page, label: string): Promise<void> {
  await page.getByRole('button', { name: '切换资料面' }).click();
  const menu = page.getByRole('menu', { name: '资料面' });
  await expect(menu).toBeVisible();
  await menu.getByRole('menuitem', { name: label, exact: true }).click();
}
