# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: authoring-approval.spec.ts >> 真实文件审批：先核对服务端diff、技术详情折叠，拒绝前后原稿不变
- Location: browser-tests/authoring-approval.spec.ts:35:1

# Error details

```
Test timeout of 120000ms exceeded.
```

```
Error: locator.fill: Test timeout of 120000ms exceeded.
Call log:
  - waiting for getByRole('searchbox')

```

# Test source

```ts
  1  | import type { Page } from '@playwright/test';
  2  | 
  3  | /**
  4  |  * 侧栏搜索现在是「先点触发器再展开」：旧 spec 直接 getByLabel('搜索对话') 会同时匹配
  5  |  * 触发按钮和输入框（strict mode），且输入框在收起时不可见。这个 helper 是唯一入口，
  6  |  * 保持旧断言（搜索框填值、服务端过滤）不变，只修定位/展开协议。
  7  |  */
  8  | export async function openSidebarSearch(page: Page): Promise<void> {
  9  |   if (await page.getByRole('searchbox').isVisible().catch(() => false)) return;
  10 |   const expand = page.getByRole('button', { name: '展开对话列表' });
  11 |   if ((await expand.count()) > 0 && (await expand.first().isVisible())) {
  12 |     await expand.first().click();
  13 |   }
  14 |   const trigger = page.getByRole('button', { name: '搜索对话' });
  15 |   if ((await trigger.count()) > 0) {
  16 |     await trigger.first().click();
  17 |   }
  18 | }
  19 | 
  20 | export async function fillSidebarSearch(page: Page, text: string): Promise<void> {
  21 |   await openSidebarSearch(page);
> 22 |   await page.getByRole('searchbox').fill(text);
     |                                     ^ Error: locator.fill: Test timeout of 120000ms exceeded.
  23 | }
  24 | 
```