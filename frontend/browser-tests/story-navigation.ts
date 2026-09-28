import { expect, type Page } from '@playwright/test';

const ADVANCED_FACES = new Set(['事实', '记忆', '历史']);

export async function openStoryPanel(page: Page): Promise<void> {
  await page.getByRole('button', { name: '故事资料' }).click();
  await expect(page.getByTestId('story-panel')).toBeVisible();
}

export async function selectStoryFace(page: Page, label: string): Promise<void> {
  const tab = page.getByRole('tab', { name: label, exact: true });
  if (ADVANCED_FACES.has(label)) {
    if (!(await tab.isVisible().catch(() => false))) {
      await page.getByRole('button', { name: '高级资料' }).click();
    }
  } else if (!(await tab.isVisible().catch(() => false))) {
    await page.getByRole('button', { name: '返回故事资料' }).click();
  }
  await tab.click();
}
