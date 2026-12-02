import { expect, test, type APIRequestContext } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test.beforeAll(async ({ request }) => { await ensureExistingStoryWorkspace(request); });

async function seed(request: APIRequestContext, stem: string) {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const folder = `${stem}目录`;
  const document = `${stem}文稿.md`;
  expect((await request.post(`/api/folders?project_id=${project}`, { data: { path: folder } })).ok()).toBe(true);
  expect((await request.post(`/api/notes/${encodeURIComponent(document)}?project_id=${project}`, {
    data: { content: '用于目录操作验证的正文。', if_absent: true, operation_id: `hover-${stem}` },
  })).ok()).toBe(true);
  return [folder, document];
}

test('文稿和目录的操作入口随悬停显示，键盘与展开菜单保持可用', async ({ page, request }) => {
  const paths = await seed(request, '悬停');
  for (const theme of ['light', 'dark']) {
    await page.goto('/');
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '文稿', exact: true }).click();
    const tree = page.getByRole('tree', { name: '项目文件' });
    for (const path of paths) {
      const row = tree.locator(`[role="treeitem"][data-path="${path}"]`);
      const trigger = row.getByRole('button', { name: /的操作菜单$/ });
      const actions = trigger.locator('..');
      await expect(row).toBeVisible();
      await page.mouse.move(1, 1);
      await expect(actions).toHaveCSS('opacity', '0');
      await row.hover();
      await expect(actions).toHaveCSS('opacity', '1');
      await page.mouse.move(1, 1);
      await expect(actions).toHaveCSS('opacity', '0');
      await trigger.focus();
      await expect(actions).toHaveCSS('opacity', '1');
      await trigger.press('Enter');
      const menu = page.getByRole('menu');
      await expect(menu).toBeVisible();
      await page.mouse.move(1, 1);
      await expect(row.locator('.document-row-actions')).toHaveCSS('opacity', '1');
      await menu.press('Escape');
      await expect(menu).not.toBeVisible();
      await expect(row).toBeFocused();
      // Blur this row before checking the next one, without selecting or opening a document.
      await page.getByRole('button', { name: '新建文稿或目录' }).focus();
    }
  }
});

test.describe('触屏文稿目录', () => {
  test.use({ hasTouch: true });
  test('文稿和目录的操作入口常驻并可点开', async ({ page, request }) => {
    const paths = await seed(request, '触屏');
    await page.goto('/');
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '文稿', exact: true }).click();
    const tree = page.getByRole('tree', { name: '项目文件' });
    for (const path of paths) {
      const row = tree.locator(`[role="treeitem"][data-path="${path}"]`);
      const trigger = row.getByRole('button', { name: /的操作菜单$/ });
      await expect(trigger).toBeVisible();
      await expect(trigger.locator('..')).toHaveCSS('opacity', '1');
      await trigger.tap();
      await expect(page.getByRole('menu')).toBeVisible();
      await page.getByRole('menu').press('Escape');
    }
  });
});
