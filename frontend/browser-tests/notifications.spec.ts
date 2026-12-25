import { expect, test } from '@playwright/test';

/**
 * Browser gate for the real project notification inbox.
 *
 * The backend materializes notifications from durable project facts. This
 * test creates two pending canon proposals through the real API, then checks
 * the bell, unread count, read persistence across reload, mark-all-read,
 * dismissal, and routing into the existing version workspace.
 */
test('通知收件箱：真实提案生成未读、已读持久化、全部已读、移除与跳转', async ({ page, request }) => {
  const projectId = `notifications-${Date.now()}`;
  const name = '通知门禁 · 灯塔计划';
  const created = await request.post('/api/story/projects', {
    data: { project_id: projectId, name, description: 'notification inbox browser gate' },
  });
  expect(created.ok()).toBe(true);

  for (const [index, kind] of ['fact', 'relationship'].entries()) {
    const proposal = await request.post(`/api/story/proposals?project_id=${encodeURIComponent(projectId)}`, {
      data: {
        kind,
        payload: { name: `提案 ${index + 1}`, value: '等待作者审阅' },
        source_revision: `rev-${index + 1}`,
      },
    });
    expect(proposal.ok()).toBe(true);
  }

  const externalRequests: string[] = [];
  page.on('request', (request) => {
    const hostname = new URL(request.url()).hostname;
    if (!['127.0.0.1', 'localhost'].includes(hostname)) externalRequests.push(request.url());
  });

  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText('项目', { timeout: 10_000 });
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  const switcher = page.getByTestId('project-switcher');
  await expect(switcher).toBeVisible();
  await switcher.getByRole('listbox', { name: '已有项目' }).getByRole('option', { name: new RegExp(name) }).click();
  await switcher.getByRole('button', { name: '切换项目' }).click();
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);

  const bell = page.getByRole('button', { name: '通知：2 条未读' });
  await expect(bell).toBeVisible();
  await bell.click();
  const dialog = page.getByRole('dialog', { name: '通知' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAttribute('data-side', 'left');
  const dialogBox = await dialog.boundingBox();
  expect(dialogBox?.x).toBe(0);
  expect(dialogBox?.width).toBeLessThanOrEqual(440);
  await expect(dialog.getByText('2 条未读')).toBeVisible();
  await expect(dialog.getByText('正典提案等待审阅')).toHaveCount(2);
  await expect(dialog.getByText('有一份「fact」提案等待你确认。')).toBeVisible();
  await expect(dialog.getByText('有一份「relationship」提案等待你确认。')).toBeVisible();

  // Opening a notification marks it read and routes to the existing version
  // workspace's proposals tab; it does not create a second notification page.
  await dialog.getByRole('button', { name: /有一份「fact」提案等待你确认/ }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId('version-workspace')).toBeVisible();
  await expect(page.getByTestId('version-tab-proposals')).toHaveAttribute('aria-selected', 'true');

  // Read state is durable: a reload still shows one unread notification.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('workspace-status')).toContainText(projectId);
  const bellAfterReload = page.getByRole('button', { name: '通知：1 条未读' });
  await expect(bellAfterReload).toBeVisible();
  await bellAfterReload.click();
  const reopened = page.getByRole('dialog', { name: '通知' });
  await expect(reopened.getByText('1 条未读')).toBeVisible();
  await expect(reopened.getByText('正典提案等待审阅')).toHaveCount(2);

  await reopened.getByRole('button', { name: '全部标为已读' }).click();
  await expect(reopened.getByText('0 条未读')).toBeVisible();
  await expect(page.getByRole('button', { name: '通知', exact: true })).toBeVisible();

  // Dismissing the remaining rows leaves an honest empty inbox.
  const dismissButtons = reopened.getByRole('button', { name: /移除通知/ });
  await dismissButtons.first().click();
  await dismissButtons.first().click();
  await expect(reopened.getByText('还没有通知')).toBeVisible();
  await reopened.getByRole('button', { name: '关闭通知' }).click();
  await expect(reopened).toBeHidden();
  expect(externalRequests).toEqual([]);
});
