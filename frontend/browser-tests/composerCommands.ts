import { expect, type Page } from '@playwright/test';

/** Select a composer slash command through the same text entry the author uses. */
export async function chooseComposerCommand(page: Page, label: string): Promise<void> {
  // Type the command label after the slash so the target row is at the top of the
  // list; at 390px a long menu's lower rows are below the fold and a coordinate
  // click can miss them.
  const box = page.getByRole('textbox', { name: '创作要求' });
  await box.fill(`/${label}`);
  await expect(page.getByRole('option').filter({ hasText: label }).first()).toBeVisible();
  // Async skill/POV rows can re-render the list between mousedown and mouseup.
  // Keyboard selection goes through the same composer handler without that race.
  await box.press('Enter');
}

export async function chooseWorkflow(page: Page, label: string): Promise<void> {
  await chooseComposerCommand(page, label);
}
