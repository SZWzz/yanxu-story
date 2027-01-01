import { expect, test } from '@playwright/test';

import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';

/**
 * 登录页（2026-12-01 重做）。
 *
 * 这一页以前是两块硬编码深色的 HTML，从不跟随作者的浅/深色选择；现在由后端统一渲染，
 * 颜色只来自 `globals.css` 的语义 token。浏览器这一层量三件单元测试量不到的事：
 *
 * 1. 浅色和深色真的换了一套 token（不是只换了一个 class）；
 * 2. 390 宽的机器上没有横向滚动；
 * 3. 「邀请码注册」是普通链接，点过去就是注册表单（不依赖前端 bundle 的 JS）。
 */

const PASSWORD_PORT = 4760;
const IDENTITY_PORT = 4761;

test.describe('本地密码模式', () => {
  let backend: IsolatedBackend | undefined;

  test.beforeAll(async () => {
    backend = await startIsolatedBackend(
      PASSWORD_PORT,
      {
        AUTHENTICATION_ENABLED: 'true',
        AUTHENTICATION_PASSWORD: 'browser-login-pass-123',
        AUTHENTICATION_SECRET_KEY: 'browser-login-secret',
      },
      'backend.main:app',
      { ensureWorkspace: false },
    );
  });

  test.afterAll(async () => {
    await backend?.stop();
  });

  test('renders the password form without the UI bundle and never overflows at 390', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`http://127.0.0.1:${PASSWORD_PORT}/login`);

    await expect(page.getByRole('heading', { name: '输入访问密码' })).toBeVisible();
    await expect(page.locator('input[name="password"]')).toBeVisible();

    for (const control of [page.locator('input[name="password"]'), page.getByRole('button')]) {
      expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
});

test.describe('账号模式', () => {
  let backend: IsolatedBackend | undefined;

  test.beforeAll(async () => {
    backend = await startIsolatedBackend(
      IDENTITY_PORT,
      {
        AUTHENTICATION_ENABLED: 'false',
        STORYIDE_IDENTITY_URL: 'http://127.0.0.1:9',
        STORYIDE_IDENTITY_STORE: `${process.env.TMPDIR ?? '/tmp'}/storyide-login-page-tokens.json`,
      },
      'backend.main:app',
      { ensureWorkspace: false },
    );
  });

  test.afterAll(async () => {
    await backend?.stop();
  });

  test('switches to the invite form with a plain link', async ({ page }) => {
    await page.goto(`http://127.0.0.1:${IDENTITY_PORT}/login`);

    await page.getByRole('link', { name: '邀请码注册' }).click();

    await expect(page).toHaveURL(/mode=register/);
    await expect(page.getByRole('heading', { name: '邀请码注册' })).toBeVisible();
    await expect(page.locator('input[name="invite_code"]')).toBeVisible();
    await expect(page.locator('input[name="password"]')).toBeVisible();
  });

  test('邀请码表单在小屏可触控且不横向溢出', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto(`http://127.0.0.1:${IDENTITY_PORT}/login?mode=register`);
    for (const control of await page.locator('form :is(input:not([type="hidden"]), button, a)').all()) {
      expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });

  test('shows the readable error for an invalid invite', async ({ page }) => {
    await page.goto(`http://127.0.0.1:${IDENTITY_PORT}/login?mode=register&error=invalid_invite`);

    await expect(page.getByRole('alert')).toContainText('邀请码无效');
  });

  test('light and dark actually paint different backgrounds', async ({ page }) => {
    await page.addInitScript(() => window.localStorage.setItem('storyide.theme.v1', 'light'));
    await page.goto(`http://127.0.0.1:${IDENTITY_PORT}/login`);
    const light = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);

    await page.addInitScript(() => window.localStorage.setItem('storyide.theme.v1', 'dark'));
    await page.goto(`http://127.0.0.1:${IDENTITY_PORT}/login`);
    const dark = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);

    expect(dark).not.toBe(light);
    await expect(page.locator('html')).toHaveClass(/dark/);
  });
});
