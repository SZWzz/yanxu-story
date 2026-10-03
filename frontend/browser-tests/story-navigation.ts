import { expect, type Page } from '@playwright/test';

export async function openStoryPanel(page: Page): Promise<void> {
  await page.getByRole('button', { name: '故事资料' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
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
