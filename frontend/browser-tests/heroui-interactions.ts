import { expect, type Locator, type Page } from '@playwright/test';

/** Select an item from a controlled HeroUI v3 Select by its visible label. */
export async function chooseProjectOption(
  page: Page,
  trigger: Locator,
  optionName: string,
): Promise<void> {
  await trigger.click();
  const listbox = page.getByRole('listbox');
  await listbox.getByRole('option', { name: optionName, exact: true }).click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
}
