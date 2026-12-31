import { expect, test, type Page } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * T18 第 3 步：配置面与记忆面打的是真后端与真构建产物。
 *
 * 两条性质只有真机才答得出来：
 * 1. 密钥只进不出 —— 读回的 DTO 里没有它，界面字段永远是空的，清除是显式动作；
 * 2. 连接测试的答复由服务端定性 —— 连不上就说连不上并带 code，模拟答复就说这是模拟；
 *    界面自己不发 `fake_response`，所以它不可能"造"出一条成功。
 * 记忆面守的是候选/已采用的边界：采用是作者的动作，最后以服务端列表为准。
 */

let project = '';
let stamp = '';
/** 用例戳默认取自标题（中文），做密钥会撞上"发不出去"的校验，所以另给一个纯 ASCII 的。 */
let keyTag = '';

test.use({ viewport: { width: 1600, height: 900 } });

test.beforeEach(async ({ request }, testInfo) => {
  await ensureExistingStoryWorkspace(request);
  project = (await (await request.get('/api/config')).json()).story.projectId;
  stamp = testInfo.title.replace(/[^\p{L}\p{N}]+/gu, '').slice(0, 10);
  keyTag = testInfo.testId.replace(/[^A-Za-z0-9]/g, '').slice(0, 12) || 'fallback';
});

async function openSettings(page: Page) {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
}

test('密钥只进不出，连不上就说连不上', async ({ page, request }) => {
  const configured = await request.put(`/api/story/model-settings?project_id=${project}`, {
    data: { provider: 'openai', base_url: 'https://127.0.0.1:9/v1', model: 'nowhere', api_key: `sk-${keyTag}` },
  });
  expect(configured.status()).toBe(200);
  // 服务端先自证：写请求的响应里没有任何字段带着这个密钥（含嵌套的 provider_credentials）。
  const echoed = JSON.stringify(await configured.json());
  expect(echoed).not.toContain(`sk-${keyTag}`);
  const keys: string[] = [];
  const walk = (value: unknown) => {
    if (Array.isArray(value)) return value.forEach(walk);
    if (value && typeof value === 'object') {
      for (const [name, child] of Object.entries(value as Record<string, unknown>)) {
        keys.push(name);
        walk(child);
      }
    }
  };
  walk(await configured.json().catch(() => null));
  expect(keys.filter((name) => name === 'api_key')).toEqual([]);

  await openSettings(page);
  await page.getByTestId('shared-provider-pool').getByRole('button', { name: /^OpenAI\b/ }).first().click();
  const key = page.getByLabel('模型服务 API 密钥');
  await expect(key).toHaveValue('');
  await expect(key).toHaveAttribute('type', 'password');
  await expect(page.getByText(/API 密钥（已加密保存/)).toBeVisible();
  expect(await page.locator('[data-testid="settings-panel"]').innerText()).not.toContain(`sk-${keyTag}`);

  await page.getByRole('button', { name: '测试连接' }).click();
  const verdict = page.getByTestId('connection-verdict');
  await expect(verdict).toContainText('连不上');
  await expect(verdict).toContainText('请检查');
  await expect(verdict.locator('details')).not.toHaveAttribute('open');
  await expect(verdict).toContainText('provider_unavailable');
  await expect(verdict).not.toContainText('连接成功');

  await page.getByRole('button', { name: /清除.*密钥/ }).click();
  await expect(page.getByText(/API 密钥（未配置/)).toBeVisible();
  const after = (await (await request.get(`/api/story/model-settings?project_id=${project}`)).json()) as {
    has_api_key: boolean;
  };
  expect(after.has_api_key).toBe(false);

  // 不能发出去的密钥在保存这一笔就被拒：界面要说得清为什么，且不留"已配置"的假象。
  await key.fill('sk-密钥发不出去');
  await page.getByTestId('settings-panel').getByRole('button', { name: '保存设置', exact: true }).click();
  await expect(page.getByTestId('shared-provider-pool')).toContainText(/api_key|密钥/);
  // 被拒的写不留痕：这一份设置仍然写着"未配置"。
  await expect(page.getByText(/API 密钥（未配置/)).toBeVisible();

  // 全局设置是共享的：本用例把它留在"离线"，别给后面的用例换一个 provider。
  const reset = await request.put(`/api/story/model-settings?project_id=${project}`, {
    data: { provider: 'offline', base_url: '', model: '' },
  });
  expect(reset.status()).toBe(200);
});

test('记忆：候选要作者采用才算数，采用与否以服务端列表为准', async ({ page, request }) => {
  const proposed = await request.post('/api/agent/memory/long-term', {
    data: { kind: 'preference', content: `船名不能改-${stamp}`, title: '' },
  });
  expect(proposed.status()).toBe(201);
  const memory = (await proposed.json()).memory as { id: string; status: string; revision: number };
  expect(memory.status).toBe('candidate');

  await page.goto('/');
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '项目故事记忆', exact: true }).click();
  const pile = page.getByTestId('memory-candidate-row');
  await expect(pile.filter({ hasText: `船名不能改-${stamp}` })).toBeVisible();
  // 已采用那一堆此刻不许出现这一条。
  await expect(page.getByTestId('memory-active-row').filter({ hasText: `船名不能改-${stamp}` })).toHaveCount(0);

  await page.getByRole('button', { name: '采用' }).click();
  await expect(page.getByText('已采用，助手会参考这条记忆。')).toBeVisible();
  await expect(page.getByTestId('memory-active-row').filter({ hasText: `船名不能改-${stamp}` })).toBeVisible();

  const face = (await (await request.get(`/api/agent/memory?project_id=${project}&limit=50`)).json()) as {
    memories: { id: string }[];
    candidates: { id: string }[];
  };
  expect(face.memories.map((item) => item.id)).toContain(memory.id);
  expect(face.candidates.map((item) => item.id)).not.toContain(memory.id);
});

test('界面记下的新记忆先是候选，不是既成事实', async ({ page, request }) => {
  const content = `叙述用短句-${stamp}`;
  await page.goto('/');
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '项目故事记忆', exact: true }).click();

  await page.getByLabel('新记忆内容').fill(content);
  await page.getByRole('button', { name: '记为候选' }).click();
  await expect(page.getByTestId('memory-candidate-row').filter({ hasText: content })).toBeVisible();

  const face = (await (await request.get(`/api/agent/memory?project_id=${project}&limit=50`)).json()) as {
    memories: { content: string }[];
    candidates: { content: string }[];
  };
  expect(face.candidates.map((item) => item.content)).toContain(content);
  expect(face.memories.map((item) => item.content)).not.toContain(content);
});

test('主题：深色那一套令牌真的挂得上，并且活过一次刷新', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
  // 探针指向外壳根（`data-theme-frame`），不要用工具类名 `.bg-canvas`：
  // 类名不是契约，2026-10-06 给设置面补 window 卡时就把最后一个常驻的 `bg-canvas`
  // 换成了 `bg-surface`，这条用例当场因为"找不到元素"而超时。
  const canvas = page.locator('[data-theme-frame]').first();
  const light = await canvas.evaluate((node) => getComputedStyle(node).backgroundColor);
  await page.getByRole('button', { name: '外观与排版', exact: true }).click();
  await page.getByRole('tab', { name: '深色' }).click();
  await expect(page.evaluate(() => document.documentElement.classList.contains('dark'))).resolves.toBe(true);
  const dark = await canvas.evaluate((node) => getComputedStyle(node).backgroundColor);
  expect(dark).not.toBe(light);

  // 刷新之后仍是深色：偏好落在浏览器本地，不靠内存。
  await page.reload();
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await expect(page.getByTestId('settings-panel')).toBeVisible();
  await expect(page.evaluate(() => document.documentElement.classList.contains('dark'))).resolves.toBe(true);
  await expect(page.locator('[data-theme-frame]').first()).toHaveCSS('background-color', dark);

  // 复位：这台浏览器上下文是共享的，别把后面的用例留在深色里。
  await page.getByRole('button', { name: '外观与排版', exact: true }).click();
  await page.getByRole('tab', { name: '浅色' }).click();
  await expect(page.evaluate(() => document.documentElement.classList.contains('dark'))).resolves.toBe(false);
});
