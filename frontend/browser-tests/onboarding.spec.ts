import { expect, test, request as apiRequest, type APIRequestContext, type Page } from '@playwright/test';
import { spawn, type ChildProcess } from 'node:child_process';
import { rmSync } from 'node:fs';
import { join } from 'node:path';
import { backendPython, isolatedSettings, isolatedWorkspace } from './pythonCommand';

// An independent, genuinely empty workspace; other browser suites may seed projects.
const ORIGIN = 'http://127.0.0.1:4201';
const { root, vault, settingsDir } = isolatedWorkspace('yanxu-setup-modal-');
let server: ChildProcess;
let api: APIRequestContext;
let workspaceRoot = '';

test.beforeAll(async () => {
  api = await apiRequest.newContext({ baseURL: ORIGIN });
  server = spawn(backendPython(join(process.cwd(), '..')), ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '4201', '--log-level', 'warning'], {
    cwd: join(process.cwd(), '..'),
    env: {
      ...process.env, NOTES_DIR: vault, PLUGINS_DIR: join(vault, 'plugins'),
      AUTHENTICATION_ENABLED: 'false', STORYIDE_IDENTITY_URL: '', ...isolatedSettings(settingsDir),
    },
    stdio: 'ignore',
  });
  for (let i = 0; i < 80; i++) {
    if (server.exitCode !== null) throw new Error('Setup test backend stopped before becoming ready');
    try {
      if ((await api.get('/health')).ok()) {
        const config = await (await api.get('/api/config')).json();
        expect(config.workspaceRoot).toContain('yanxu-setup-modal-');
        workspaceRoot = config.workspaceRoot;
        return;
      }
    } catch { /* Wait only for the private test server. */ }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error('Setup test backend did not become ready');
});

test.afterAll(async () => {
  if (server && server.exitCode === null && server.signalCode === null) {
    const exited = new Promise<void>(resolve => server.once('exit', () => resolve()));
    server.kill('SIGTERM');
    await Promise.race([exited, new Promise<void>(resolve => setTimeout(resolve, 5000))]);
    if (server.exitCode === null && server.signalCode === null) {
      server.kill('SIGKILL');
      await exited;
    }
  }
  await api?.dispose();
  rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
});

test.beforeEach(async ({}, info) => {
  if (info.title.startsWith('首次初始化')) return;
  const catalog = await (await api.get('/api/story/projects')).json();
  if (!catalog.projects.some((project: { id: string }) => project.id === 'default')) {
    expect((await api.post('/api/story/projects', { data: { project_id: 'default', name: '雨夜来信' } })).ok()).toBe(true);
  }
});

async function openSetup(page: Page) {
  await page.getByRole('button', { name: '切换项目', exact: true }).click();
  await page.getByRole('button', { name: '初始化设置', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '初始化砚叙' })).toBeVisible();
}

async function setView(page: Page, theme: string, width: number) {
  await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
  await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
  await page.reload();
  await expect(page.getByRole('dialog', { name: '初始化砚叙' })).toBeVisible();
}

test('首次初始化三步独立于首页，浅深色三宽度，真实创建后可跳过AI', async ({ page }, info) => {
  test.setTimeout(90000);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(ORIGIN);
  const dialog = page.getByRole('dialog', { name: '初始化砚叙' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: '确认存储位置' })).toBeVisible();
  await expect(dialog.getByText(workspaceRoot)).toBeVisible();
  await dialog.getByRole('button', { name: '稍后设置', exact: true }).click();
  await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
  await expect(page.getByRole('region', { name: '作品起步指南' })).toHaveCount(0);
  await expect(page.getByText('已有内容？使用创作工具', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '开始写作任务：按蓝图写章节', exact: true }).click();
  await expect(dialog).toBeVisible();
  expect((await (await api.get('/api/story/projects')).json()).projects).toHaveLength(0);

  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await setView(page, theme, width);
    const bounds = await dialog.boundingBox();
    expect(bounds).not.toBeNull();
    expect(Math.abs(bounds!.x + bounds!.width / 2 - width / 2)).toBeLessThan(2);
    expect(Math.abs(bounds!.y + bounds!.height / 2 - (width === 390 ? 844 : 1000) / 2)).toBeLessThan(2);
    await expect(dialog.getByRole('button', { name: '使用此位置' })).toBeInViewport();
    await expect(dialog.getByRole('button', { name: '更改位置…' })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`setup-workspace-${theme}-${width}.png`), animations: 'disabled' });
    await dialog.getByRole('button', { name: '使用此位置' }).click();
    await expect(dialog.getByLabel('作品名称', { exact: true })).toBeVisible();
    await expect(dialog.getByLabel('项目编号', { exact: true })).toHaveCount(0);
    await expect(dialog.getByRole('button', { name: /^(创建作品|保存名称)并继续$/ })).toBeInViewport();
    await page.screenshot({ path: info.outputPath(`setup-project-${theme}-${width}.png`), animations: 'disabled' });
    await dialog.getByRole('button', { name: '上一步' }).click();
  }
  await dialog.getByRole('button', { name: '使用此位置' }).click();
  await dialog.getByLabel('作品名称', { exact: true }).fill('雨夜来信');
  await dialog.getByLabel('作品简介（选填）').fill('一个守灯人与旧信的故事。');
  await dialog.getByRole('button', { name: /^(创建作品|保存名称)并继续$/ }).click();
  await expect(dialog.getByRole('heading', { name: '需要 AI 协作吗？' })).toBeVisible();
  const catalog = await (await api.get('/api/story/projects')).json();
  expect(catalog.projects).toHaveLength(1);
  expect(catalog.projects[0].name).toBe('雨夜来信');
  expect(catalog.projects[0].description).toBe('一个守灯人与旧信的故事。');
  for (const theme of ['light', 'dark']) for (const width of [1440, 749, 390]) {
    await setView(page, theme, width);
    await expect(dialog.getByRole('button', { name: '先自己写，进入创作' })).toBeInViewport();
    await page.screenshot({ path: info.outputPath(`setup-model-${theme}-${width}.png`), animations: 'disabled' });
  }
  await dialog.getByRole('button', { name: '先自己写，进入创作' }).click();
  await expect(dialog).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText('开始这本作品', { exact: true })).toHaveCount(0);
  const facts = await (await api.get('/api/story/projects/default/onboarding')).json();
  expect(await page.evaluate(scope => JSON.parse(localStorage.getItem(`yanxu:project-setup:v1:${scope}`) ?? 'null')?.status, facts.scope)).toBe('completed');
  for (const [theme, width] of [['light', 1440], ['dark', 390]] as const) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.evaluate(value => localStorage.setItem('storyide.theme.v1', value), theme);
    await page.reload();
    await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
    await expect(dialog).toHaveCount(0);
    await page.screenshot({ path: info.outputPath(`home-without-guide-${theme}-${width}.png`), animations: 'disabled' });
  }
});

test('已有作品可手动重开初始化，Esc返回原页面并保留未发送要求', async ({ page }) => {
  await page.goto(ORIGIN);
  const input = page.getByRole('textbox', { name: '创作要求' });
  await input.fill('这段要求需要保留');
  await openSetup(page);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: '初始化砚叙' })).toHaveCount(0);
  await expect(input).toHaveValue('这段要求需要保留');
  await page.reload();
  await expect(page.getByRole('heading', { name: '可以从这里开始' })).toBeVisible();
  await expect(page.getByRole('dialog', { name: '初始化砚叙' })).toHaveCount(0);
});

test('模型表单复用原保存协议，未保存时明确放弃，密钥不进入初始化记录', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  let settings = { provider: 'openai', base_url: 'https://example.invalid/v1', model: '', timeout_seconds: 30, reasoning_effort: 'none', effective_reasoning_effort: 'none', reasoning_effort_options: [{ value: 'none' }], has_api_key: false, secret_storage: 'none', status: 'offline', scope: 'global' };
  const saved: Record<string, unknown>[] = [];
  let tests = 0;
  await page.route('**/api/story/model-settings?*', async route => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON();
      saved.push(body);
      settings = { ...settings, model: body.model || settings.model, has_api_key: Boolean(body.api_key), status: 'ready' };
    }
    await route.fulfill({ json: settings });
  });
  await page.route('**/api/story/model-settings/providers?*', route => route.fulfill({ json: { providers: [{ id: 'openai', label: 'OpenAI', base_url: 'https://example.invalid/v1', model: '' }] } }));
  await page.route('**/api/story/model-settings/models?*', route => route.fulfill({ json: { status: 'unavailable', provider: 'openai', models: [], message: '可手动填写模型名' } }));
  await page.route('**/api/story/ai/test?*', async route => { tests += 1; await route.fulfill({ status: 503, json: { detail: 'test should be explicit' } }); });
  await page.goto(ORIGIN);
  await openSetup(page);
  const dialog = page.getByRole('dialog', { name: '初始化砚叙' });
  await dialog.getByRole('button', { name: '使用此位置' }).click();
  await dialog.getByRole('button', { name: '继续', exact: true }).click();
  await dialog.getByRole('button', { name: '现在配置 AI' }).click();
  await expect(dialog.getByRole('tablist', { name: '连接设置分类' })).toHaveCount(0);
  await expect(dialog.getByTestId('settings-panel')).toBeVisible();
  await dialog.getByRole('textbox', { name: /^模型$/ }).fill('setup-test-model');
  await dialog.getByLabel(/^API 密钥/).fill('setup-test-key');
  await page.getByRole('button', { name: '关闭初始化' }).click();
  await expect(page.getByRole('alertdialog', { name: '未保存的 AI 配置' })).toBeVisible();
  await page.getByRole('button', { name: '继续配置', exact: true }).click();
  await expect(dialog.getByLabel(/^API 密钥/)).toHaveValue('setup-test-key');
  await dialog.getByRole('button', { name: '保存 AI 配置' }).click();
  await expect(dialog.getByTestId('settings-notice')).toContainText('已保存');
  await expect(dialog.getByLabel(/^API 密钥/)).toHaveValue('');
  expect(saved).toHaveLength(1);
  expect(saved[0]).toMatchObject({ model: 'setup-test-model', api_key: 'setup-test-key' });
  expect(tests).toBe(0);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain('setup-test-key');
  await page.screenshot({ path: info.outputPath('setup-model-configured-light-1440.png'), animations: 'disabled' });
  await setView(page, 'dark', 390);
  await dialog.getByRole('button', { name: '查看 AI 配置' }).click();
  await expect(dialog.getByRole('textbox', { name: /^模型$/ })).toHaveValue('setup-test-model');
  await expect(dialog.getByRole('button', { name: '进入创作', exact: true })).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath('setup-model-configured-dark-390.png'), animations: 'disabled' });
  await dialog.getByRole('button', { name: '进入创作', exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});

test('读取失败不会当作无项目，手动打开后能原位重试', async ({ page }) => {
  await page.route('**/api/story/projects/default/onboarding', route => route.fulfill({ status: 503, json: { detail: 'unavailable' } }));
  await page.goto(ORIGIN);
  await openSetup(page);
  const dialog = page.getByRole('dialog', { name: '初始化砚叙' });
  await expect(dialog.getByText('作品状态暂时无法读取，请重试。')).toBeVisible();
  await expect(dialog.getByLabel('作品名称', { exact: true })).toHaveCount(0);
  await page.unroute('**/api/story/projects/default/onboarding');
  await dialog.getByRole('button', { name: '重新读取作品状态' }).click();
  await expect(dialog.getByRole('heading', { name: '确认存储位置' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});
