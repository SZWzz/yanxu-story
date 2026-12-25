'use strict';

// Exercise a real packaged renderer and author-confirmed workspace selection.
// No auto-workspace smoke hook: all data and desktop settings live in temp dirs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { _electron } = require(require.resolve('playwright', { paths: [path.resolve(__dirname, '../../frontend')] }));

async function main() {
  const index = process.argv.indexOf('--app');
  if (index < 0 || !process.argv[index + 1]) throw new Error('usage: node smoke-first-run.js --app <packaged executable>');
  const executablePath = path.resolve(process.argv[index + 1]);
  if (process.platform === 'darwin') {
    const contents = path.resolve(path.dirname(executablePath), '..');
    const plistPath = path.join(contents, 'Info.plist');
    const iconName = execFileSync('/usr/bin/plutil', ['-extract', 'CFBundleIconFile', 'raw', plistPath], { encoding: 'utf8' }).trim();
    const expected = fs.readFileSync(path.resolve(__dirname, '../assets/icon.icns'));
    const digest = (value) => createHash('sha256').update(value).digest('hex');
    assert.equal(digest(fs.readFileSync(path.join(contents, 'Resources', iconName))), digest(expected), 'Packaged app must contain the project icon, not the Electron default');
    const minOs = execFileSync('/usr/bin/plutil', ['-extract', 'LSMinimumSystemVersion', 'raw', plistPath], { encoding: 'utf8' }).trim();
    assert.ok(minOs.length > 0, 'Info.plist must declare LSMinimumSystemVersion');
    const localizations = execFileSync('/usr/bin/plutil', ['-extract', 'CFBundleLocalizations', 'json', '-o', '-', plistPath], { encoding: 'utf8' });
    assert.ok(JSON.parse(localizations).includes('zh_CN'), 'Info.plist CFBundleLocalizations must include zh_CN');
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-first-run-'));
  const userData = path.join(root, 'user-data');
  const workspace = path.join(root, '选择的工作区 with spaces');
  fs.mkdirSync(workspace);
  const env = {
    ...process.env, YANXU_DESKTOP_USER_DATA: userData,
    AUTHENTICATION_ENABLED: 'false',
    STORYIDE_PROVIDER_CONFIG_FILE: path.join(root, 'credentials', 'providers.json'),
    OPENCODE_AUTH_FILE: path.join(root, 'opencode-auth.json'),
    XDG_CONFIG_HOME: path.join(root, 'config'),
  };
  delete env.YANXU_DESKTOP_SMOKE_WORKSPACE;
  delete env.YANXU_DESKTOP_SMOKE_RESULT;
  let app;
  try {
    app = await _electron.launch({ executablePath, env, timeout: 30000 });
    let page = await app.firstWindow();
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach((window) => window.hide()));
    await page.waitForLoadState('domcontentloaded');
    await page.waitForFunction(() => Boolean(window.yanxuDesktop));
    const first = await page.evaluate(() => window.yanxuDesktop.getStatus());
    assert.equal(first.phase, 'first-run');
    assert.equal(first.isPackaged, true);
    const menuSummary = await app.evaluate(({ Menu }) => {
      const appMenu = Menu.getApplicationMenu();
      if (!appMenu) return null;
      const collectLabels = (items) => items.flatMap((item) => [
        item.label || '',
        ...(item.submenu ? collectLabels(item.submenu.items) : []),
      ]);
      return {
        topLabels: appMenu.items.map((item) => item.label),
        allLabels: collectLabels(appMenu.items),
      };
    });
    if (process.platform === 'darwin') {
      assert.ok(menuSummary, 'macOS must keep an application menu for editing shortcuts');
      for (const label of ['文件', '编辑', '视图', '窗口', '帮助']) {
        assert.ok(menuSummary.topLabels.includes(label), `macOS menu missing ${label}`);
      }
      assert.equal(
        menuSummary.allLabels.some((label) => /Learn More|Toggle Developer Tools/i.test(label)),
        false,
        'packaged menu must not expose Learn More or Toggle Developer Tools',
      );
    } else {
      assert.equal(menuSummary, null, 'Windows/Linux packaged builds must hide the default application menu bar');
    }
    await page.getByRole('heading', { name: '为作品选一个位置', exact: true }).waitFor();
    assert.equal(fs.existsSync(path.join(userData, 'desktop-settings.json')), false);
    assert.equal(fs.existsSync(path.join(workspace, '.storyide')), false);
    // Stub only the OS folder-dialog response, then click the actual renderer UI.
    await app.evaluate(({ dialog }, selected) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [selected] }); }, workspace);
    // Hidden Windows windows can suspend animation frames, preventing Playwright
    // from observing a stable target. Exercise the actual visible UI for clicks.
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach((window) => window.show()));
    await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
    const selected = await page.evaluate(() => window.yanxuDesktop.getStatus());
    assert.equal(selected.phase, 'ready');
    assert.equal(selected.workspaceRoot, fs.realpathSync(workspace));
    assert.equal(JSON.parse(fs.readFileSync(path.join(userData, 'desktop-settings.json'), 'utf8')).workspaceRoot, fs.realpathSync(workspace));
    await app.close();
    app = null;
    app = await _electron.launch({ executablePath, env, timeout: 30000 });
    page = await app.firstWindow();
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach((window) => window.hide()));
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
    const restored = await page.evaluate(() => window.yanxuDesktop.getStatus());
    assert.equal(restored.phase, 'ready');
    assert.equal(restored.workspaceRoot, selected.workspaceRoot);
    console.log(JSON.stringify({ ok: true, firstRun: 'renderer confirmed', selectedWorkspace: 'persisted', restart: 'ready', isPackaged: true }));
  } finally {
    if (app) await app.close();
    fs.rmSync(root, { recursive: true, force: true });
  }
}

main().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
