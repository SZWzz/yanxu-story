import type { Page } from '@playwright/test';

/** Select a composer slash command through the same text entry the author uses. */
export async function chooseComposerCommand(page: Page, label: string): Promise<void> {
  await page.getByRole('textbox', { name: '创作要求' }).fill('/');
  await page.getByRole('option').filter({ hasText: label }).first().click();
}

export async function chooseWorkflow(page: Page, label: string): Promise<void> {
  await chooseComposerCommand(page, label);
}
