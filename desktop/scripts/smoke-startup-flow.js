'use strict';

// Real Electron + current development sidecar. Only the OS folder-dialog result
// is supplied by the test. All application preferences and works are temporary.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { _electron, expect } = require(require.resolve('@playwright/test', { paths: [path.resolve(__dirname, '../../frontend')] }));

async function main() {
  const evidenceIndex = process.argv.indexOf('--evidence');
  const evidence = evidenceIndex >= 0 ? path.resolve(process.argv[evidenceIndex + 1]) : null;
  if (evidence) fs.mkdirSync(evidence, { recursive: true });
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-startup-flow-'));
  const userData = path.join(root, 'user-data');
  const workspace = path.join(root, '作品 with spaces');
  fs.mkdirSync(workspace);
  const env = { ...process.env, PYTHONPATH: path.resolve(__dirname, '../..'), YANXU_DESKTOP_USER_DATA: userData, AUTHENTICATION_ENABLED: 'false', STORYIDE_PROVIDER_CONFIG_FILE: path.join(root, 'providers.json'), OPENCODE_AUTH_FILE: path.join(root, 'opencode-auth.json'), XDG_CONFIG_HOME: path.join(root, 'config') };
  delete env.YANXU_DESKTOP_SMOKE_WORKSPACE;
  delete env.YANXU_DESKTOP_SMOKE_RESULT;
  const options = { executablePath: require('electron'), args: [path.resolve(__dirname, '..')], env, timeout: 30000 };
  const errors = [];
  let app;
  try {
    app = await _electron.launch(options);
    let page = await app.firstWindow();
    page.on('pageerror', error => errors.push(error.message));
    await page.getByRole('heading', { name: '为作品选一个位置', exact: true }).waitFor();
    assert.equal((await page.evaluate(() => window.yanxuDesktop.getStatus())).phase, 'first-run');
    assert.equal(fs.existsSync(path.join(workspace, '.storyide')), false);
    if (evidence) await page.screenshot({ path: path.join(evidence, 'native-first-run.png') });
    await app.evaluate(({ dialog }, chosen) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [chosen] }); }, workspace);
    await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
    const initialOrigin = new URL(page.url()).origin;
    const dialog = page.getByRole('dialog', { name: '初始化砚叙' });
    await expect(dialog.getByRole('heading', { name: /^(准备第一本作品|给现有作品起个名字)$/ })).toBeVisible();
    await expect(dialog.getByRole('button', { name: '使用此位置' })).toHaveCount(0);
    if (evidence) await page.screenshot({ path: path.join(evidence, 'native-project-step.png') });
    await dialog.getByLabel('作品名称', { exact: true }).fill('启动页验收作品');
    await dialog.getByRole('button', { name: /^(创建作品|保存名称)并继续$/ }).click();
    await expect(dialog.getByRole('heading', { name: '需要 AI 协作吗？' })).toBeVisible();
    await dialog.getByRole('button', { name: /^(先自己写，进入创作|进入创作)$/ }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('button', { name: '外观', exact: true }).click();
    await page.getByTestId('theme-row').getByRole('tab', { name: '深色', exact: true }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'storyide-dark');
    const settingsPath = path.join(userData, 'desktop-settings.json');
    await expect.poll(() => JSON.parse(fs.readFileSync(settingsPath, 'utf8')).preferences.theme).toBe('dark');
    await page.getByTestId('theme-row').getByRole('tab', { name: '浅色', exact: true }).click();
    await expect.poll(() => JSON.parse(fs.readFileSync(settingsPath, 'utf8')).preferences.theme).toBe('light');
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'storyide-light');
    assert.equal(await page.evaluate(() => window.yanxuDesktop.initialTheme), 'light', 'refresh gets the latest appearance snapshot');
    if (!await page.getByRole('button', { name: '外观', exact: true }).isVisible()) await page.getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('button', { name: '外观', exact: true }).click();
    await page.getByTestId('theme-row').getByRole('tab', { name: '深色', exact: true }).click();
    await expect.poll(() => JSON.parse(fs.readFileSync(settingsPath, 'utf8')).preferences.theme).toBe('dark');
    assert.equal(JSON.parse(fs.readFileSync(settingsPath, 'utf8')).workspaceRoot, fs.realpathSync(workspace));
    await app.close(); app = null;

    app = await _electron.launch(options);
    page = await app.firstWindow();
    page.on('pageerror', error => errors.push(error.message));
    await page.emulateMedia({ colorScheme: 'light' });
    let nativeBoot = null;
    if (page.url().startsWith('file:')) {
      await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
      nativeBoot = await page.locator('[data-role="logo"]').evaluate(img => ({ loaded: img.complete && img.naturalWidth > 0, animations: img.getAnimations().length, opacity: Number(getComputedStyle(img).opacity), phase: document.querySelector('[data-role="shell"]').dataset.phase }));
      assert.equal(nativeBoot.loaded, true);
      assert.ok(nativeBoot.opacity >= 0.77);
      if (evidence) await page.screenshot({ path: path.join(evidence, 'native-restored-dark-boot.png') });
    }
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'storyide-dark');
    await expect(page.getByRole('dialog', { name: '初始化砚叙' })).toHaveCount(0);
    const restored = await page.evaluate(() => window.yanxuDesktop.getStatus());
    assert.equal(restored.phase, 'ready');
    assert.equal(restored.workspaceRoot, fs.realpathSync(workspace));
    assert.equal(restored.theme, 'dark');
    if (evidence) await page.screenshot({ path: path.join(evidence, 'native-restored-dark-workspace.png') });
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ ok: true, runtime: 'real Electron, development sidecar', firstRun: 'native selection confirmed', initialization: 'project step directly, named through real API, skipped AI', appearance: 'selected through settings UI, persisted in shell, restored against light OS', initialOrigin, restoredOrigin: new URL(page.url()).origin, nativeBoot, errors }, null, 2));
  } catch (error) {
    if (app) {
      try {
        const page = await app.firstWindow();
        console.error('failure state', JSON.stringify(await page.evaluate(() => window.yanxuDesktop.getStatus())));
        if (evidence) await page.screenshot({ path: path.join(evidence, 'native-failure.png') });
      } catch {}
    }
    throw error;
  } finally {
    if (app) await app.close();
    fs.rmSync(root, { recursive: true, force: true });
  }
}
main().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
