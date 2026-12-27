import { expect, test } from '@playwright/test';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * 一次性 vault 是空的，首屏会弹「欢迎来到砚叙」初始化弹窗，它的 backdrop
 * 会拦住「切换项目」之后的点击（2026-11-23 第三轮：这条 spec 因此 30s 超时）。
 * 先认领默认项目，让首屏直接进已有工作区。
 */
test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

async function openDefaultWorkspace(page: import('@playwright/test').Page) {
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
}

test('项目管理表单可创建项目，删除必须输入名称确认', async ({ page, request }, testInfo) => {
  const projectId = `heroui-project-${Date.now()}`;
  const projectName = `HeroUI 项目 ${projectId}`;
  let cleanupProject = false;

  try {
    await openDefaultWorkspace(page);
    await page.getByRole('button', { name: '切换项目', exact: true }).click();
    const switcher = page.getByTestId('project-switcher');
    await expect(switcher).toBeVisible();
    await switcher.getByRole('button', { name: '新建项目' }).click();

    await switcher.getByTestId('project-id-advanced').locator('summary').click();
    const idInput = switcher.getByLabel('项目 ID');
    await idInput.fill(projectId);
    await switcher.getByLabel('项目名称').fill(projectName);
    await switcher.getByLabel('项目说明（可选）').fill('HeroUI 项目管理浏览器验证');
    await expect(switcher.getByTestId('project-id-state')).toHaveText('可用');
    cleanupProject = true;
    await switcher.getByRole('button', { name: '创建项目' }).click();
    await expect(switcher.getByTestId('project-notice')).toContainText(`已创建「${projectName}」`);
    await expect(page.locator('.modal__container')).toHaveCSS('opacity', '1');
    await page.screenshot({ path: testInfo.outputPath('project-list.png') });

    const option = switcher.getByRole('listbox', { name: '已有项目' }).getByRole('option', { name: projectName });
    await expect(option).toBeVisible();
    await option.click();
    await switcher.getByRole('button', { name: `删除项目 ${projectName}` }).click();

    const confirmation = page.getByRole('alertdialog', { name: '删除项目确认' });
    await expect(confirmation).toBeVisible();
    await expect(page.locator('.alert-dialog__container')).toHaveCSS('opacity', '1');
    await page.screenshot({ path: testInfo.outputPath('project-delete-confirmation.png') });
    const confirmDelete = confirmation.getByRole('button', { name: '删除项目' });
    await expect(confirmDelete).toBeDisabled();
    await confirmation.getByLabel('输入项目名称以确认').fill(projectName);
    await expect(confirmDelete).toBeEnabled();
    await confirmDelete.click();
    await expect(switcher.getByTestId('project-notice')).toContainText(`已删除「${projectName}」`);
    cleanupProject = false;
  } finally {
    if (cleanupProject) {
      await request.delete(`/api/story/projects/${encodeURIComponent(projectId)}`, { data: { confirm: true } });
    }
  }
});
