import { expect, type Page } from '@playwright/test';

/** Select a project, then explicitly confirm switching from the HeroUI ListBox. */
export async function selectAndSwitchProject(page: Page, projectName: string) {
  const switcher = page.getByTestId('project-switcher');
  await expect(switcher).toBeVisible();
  const option = switcher
    .getByRole('listbox', { name: '已有项目' })
    .getByRole('option', { name: projectName });
  await expect(option).toBeVisible();
  await option.click();
  const confirmSwitch = switcher.getByRole('button', { name: '切换项目', exact: true });
  if (await confirmSwitch.isDisabled()) {
    await switcher.getByRole('button', { name: '关闭', exact: true }).click();
    return;
  }
  await confirmSwitch.click();
}
