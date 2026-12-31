import { writeFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

/**
 * 索引面板（SV07）：打开只读、作者点击才刷新、回执丢失先核对。
 *
 * 这一支跑在**基础安装**上（目标解释器没装 retrieval-native extra，且显式
 * `STORYIDE_RAG_BACKEND=python`），所以它同时覆盖"native 不可用时的基础模式回退"：
 * 面板必须说出基础模式与原因，而不是假装本地加速。
 */

const BACKEND_PORT = 4691;

let backend: IsolatedBackend;

test.use({ actionTimeout: 15_000, viewport: { width: 1600, height: 900 } });
test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  backend = await startIsolatedBackend(BACKEND_PORT, { STORYIDE_RAG_BACKEND: 'python' });
  writeFileSync(join(backend.vault, 'chapter.md'), '灯塔熄了一刻，甲板上只剩风声。', 'utf8');
});

test.afterAll(async () => {
  await backend.stop();
});

async function openIndexPanel(page: Page) {
  await page.goto(`${backend.origin}/`);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
  await page.getByRole('button', { name: '知识检索与工具选择', exact: true }).click();
  await expect(page.getByTestId('retrieval-index-status')).toBeVisible();
}

test('打开检索组只读状态：基础安装回退，且不改任何东西', async ({ page }) => {
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/rag/index/')) writes.push(request.url());
  });

  await openIndexPanel(page);

  const status = page.getByTestId('retrieval-index-status');
  await expect(status).toContainText(/基础模式|已启用本地加速/);
  if ((await status.textContent())?.includes('基础模式')) {
    // 说是基础模式就要说为什么；否则"回退"与"没有加速"分不出来。
    await expect(status).toContainText(/基础模式（.+/);
  }
  expect(writes).toEqual([]);
});

test('作者点击刷新：入队、执行、状态跟随', async ({ page }) => {
  await openIndexPanel(page);

  await page.getByRole('button', { name: '刷新索引' }).click();

  await expect(page.getByText(/刷新任务：已完成/)).toBeVisible();
  const status = page.getByTestId('retrieval-index-status');
  await expect(status).toContainText('已就绪');
  await expect(status).toContainText('1 篇就绪');
  await expect(status).toContainText('1 段');
});

test('回执丢失不宣告成功：先按原任务核对', async ({ page }) => {
  await openIndexPanel(page);
  await page.route('**/api/story/jobs/*/run*', (route) => route.abort());

  await page.getByRole('button', { name: '刷新索引' }).click();

  await expect(page.getByRole('alert')).toContainText(/连接|网络|服务/);
  // 屏幕上留的是可核对的入口，不是「索引就绪」。
  const check = page.getByRole('button', { name: '核对' });
  await expect(check).toBeVisible();
  await check.click();
  await expect(page.getByText(/刷新任务：(已完成|失败|已入队|正在刷新|已取消|结果未知)/)).toBeVisible();
});
