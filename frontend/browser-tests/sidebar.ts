import type { Page } from '@playwright/test';

/**
 * 侧栏搜索现在是「先点触发器再展开」：旧 spec 直接 getByLabel('搜索对话') 会同时匹配
 * 触发按钮和输入框（strict mode），且输入框在收起时不可见。这个 helper 是唯一入口，
 * 保持旧断言（搜索框填值、服务端过滤）不变，只修定位/展开协议。
 */
function conversationSearch(page: Page) {
  return page.getByRole('searchbox', { name: '搜索对话', exact: true });
}

export async function openSidebarSearch(page: Page): Promise<void> {
  if (await conversationSearch(page).isVisible()) return;
  const expand = page.getByRole('button', { name: '展开对话列表' });
  if ((await expand.count()) > 0 && (await expand.first().isVisible())) {
    await expand.first().click();
  }
  const trigger = page.getByRole('button', { name: '搜索对话' });
  if ((await trigger.count()) > 0) {
    await trigger.first().click();
  }
}

export async function fillSidebarSearch(page: Page, text: string): Promise<void> {
  await openSidebarSearch(page);
  await conversationSearch(page).fill(text);
}
