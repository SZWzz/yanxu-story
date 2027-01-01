import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

test('网页搜索首次读取失败只重读，切换服务不带出未保存密钥，丢失回执不会再次发送', async ({ page }) => {
  const backend = await startIsolatedBackend(4989, {
    STORYIDE_WEB_SEARCH_PROVIDER: '', STORYIDE_TAVILY_API_KEY: '', TAVILY_API_KEY: '',
    STORYIDE_EXA_API_KEY: '', EXA_API_KEY: '', STORYIDE_SEARXNG_BASE_URL: '', SEARXNG_BASE_URL: '',
  });
  const path = '/api/story/web-search-settings';
  try {
    expect((await backend.api.put(path, { data: {
      provider: 'tavily', searxng_base_url: 'https://search.example.test',
    } })).ok()).toBe(true);
    let reads = 0;
    let writes = 0;
    const secret = 'local-only-synthetic-test-input';
    await page.route('**' + path, async route => {
      const request = route.request();
      if (request.method() === 'GET' && ++reads === 1) {
        await route.fulfill({ status: 503, json: { detail: '首次读取中断' } });
      } else if (request.method() === 'PUT') {
        writes += 1;
        expect(request.postDataJSON()).toEqual({ api_key_provider: 'tavily', api_key: secret });
        expect((await route.fetch()).ok()).toBe(true);
        await route.fulfill({ status: 503, json: { detail: '响应中断' } });
      } else {
        await route.continue();
      }
    });
    await page.goto(backend.origin);
    await page.getByTestId('app-nav-rail').getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '网页搜索与外部工具' }).click();
    const scope = page.getByTestId('web-search-settings');
    const retry = scope.getByRole('button', { name: '重新读取网页搜索设置' });
    const save = scope.getByRole('button', { name: '保存网页搜索设置' });
    await expect(retry).toBeVisible();
    await expect(save).toBeDisabled();
    await retry.click();
    const key = scope.getByLabel('Tavily API 密钥');
    await key.fill(secret);
    await scope.getByRole('button', { name: /搜索服务/ }).click();
    await page.getByRole('option', { name: 'Exa', exact: true }).click();
    await scope.getByRole('button', { name: '继续填写' }).click();
    await expect(key).toHaveValue(secret);
    expect(writes).toBe(0);
    await save.click();
    await expect(scope.getByRole('alert')).toContainText('未确认');
    await expect(key).toHaveValue('');
    await expect(save).toBeDisabled();
    await retry.click();
    await expect(scope.getByText(/无法核对密钥内容/)).toBeVisible();
    await expect(scope.getByRole('button', { name: '清除本机密钥' })).toBeVisible();
    const actual = await (await backend.api.get(path)).json();
    expect(actual.api_keys.tavily.saved).toBe(true);
    expect(actual.searxng_base_url).toBe('https://search.example.test');
    expect(JSON.stringify(actual)).not.toContain(secret);
    expect(writes).toBe(1);
  } finally {
    await backend.stop();
  }
});

test('插件设置在窄屏首次读取失败可恢复，未保存的修改受保护', async ({ page, request }) => {
  await ensureExistingStoryWorkspace(request);
  let reads = 0;
  let writes = 0;
  const settings = { properties: {
    greeting: { type: 'string', title: '问候语' }, limit: { type: 'integer', title: '上限', minimum: 1 },
  } };
  await page.route('**/api/plugins', route => route.fulfill({ json: { plugins: [{
    id: 'reading_notes', name: '阅读笔记', version: '1.0', enabled: true, runtime: 'declarative',
    settings_schema: settings, publisher: '本地测试',
  }] } }));
  let values = { greeting: '你好', limit: 12, retained: true };
  await page.route('**/api/plugins/reading_notes/settings', async route => {
    if (route.request().method() === 'PUT') {
      writes++;
      values = route.request().postDataJSON();
      return route.fulfill({ status: 503, json: { detail: '本次回执中断' } });
    }
    if (++reads === 1) return route.fulfill({ status: 503, json: { detail: '首次读取中断' } });
    await route.fulfill({ json: { values, schema: settings } });
  });
  await page.goto('/');
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '插件', exact: true }).click();
  const plugins = page.getByTestId('plugins-settings');
  await page.setViewportSize({ width: 320, height: 640 });
  await plugins.getByRole('button', { name: '阅读笔记 设置' }).click();
  const scope = page.getByTestId('plugin-settings-form');
  const retry = scope.getByRole('button', { name: '重新读取插件设置' });
  await expect(retry).toBeVisible();
  await expect(scope.getByRole('button', { name: '保存' })).toHaveCount(0);
  await retry.click();
  const greeting = scope.getByLabel('问候语');
  await greeting.fill('重读');
  await scope.getByLabel('上限').fill('7.5');
  await scope.getByRole('button', { name: '保存' }).click();
  await expect(scope.getByRole('alert')).toContainText('上限');
  expect(writes).toBe(0);
  await expect(page.getByText('有未保存的修改')).toBeVisible();
  await scope.getByRole('button', { name: '收起' }).click();
  await scope.getByRole('button', { name: '继续编辑' }).click();
  await scope.getByLabel('上限').fill('8');
  await scope.getByRole('button', { name: '保存' }).click();
  await expect(scope.getByRole('alert')).toContainText('未确认');
  await retry.click();
  await expect(greeting).toHaveValue('重读');
  await expect(page.getByText('有未保存的修改')).toHaveCount(0);
  expect(values).toEqual({ greeting: '重读', limit: 8, retained: true });
  expect(writes).toBe(1);
  expect(await plugins.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});
