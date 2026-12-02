'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const root = path.resolve(__dirname, '../../../..');
const { _electron } = require(require.resolve('playwright', { paths: [path.join(root, 'frontend')] }));

async function main() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-native-boot-motion-'));
  const workspace = path.join(temp, 'temporary workspace');
  fs.mkdirSync(workspace);
  const env = { ...process.env, YANXU_DESKTOP_USER_DATA: path.join(temp, 'user-data'), AUTHENTICATION_ENABLED: 'false', STORYIDE_PROVIDER_CONFIG_FILE: path.join(temp, 'providers.json'), OPENCODE_AUTH_FILE: path.join(temp, 'auth.json'), XDG_CONFIG_HOME: path.join(temp, 'config') };
  delete env.YANXU_DESKTOP_SMOKE_WORKSPACE;
  delete env.YANXU_DESKTOP_SMOKE_RESULT;
  let app;
  const samples = [];
  try {
    app = await _electron.launch({ executablePath: process.argv[2], env, timeout: 30000 });
    const page = await app.firstWindow();
    await page.getByRole('heading', { name: '先确认工作区位置', exact: true }).waitFor();
    assert.equal(await page.locator('[data-role="logo"]').evaluate((img) => img.complete && img.naturalWidth === 512 && img.getAnimations().length === 0), true);
    await page.screenshot({ path: path.join(__dirname, 'native-first-run.png') });
    await page.exposeFunction('reportNativeBootFrame', (value) => samples.push(value));
    await page.evaluate(() => {
      function sample() {
        const shell = document.querySelector('[data-role="shell"]');
        const logo = document.querySelector('[data-role="logo"]');
        if (shell && shell.dataset.phase === 'starting') {
          window.reportNativeBootFrame({ phase: shell.dataset.phase, opacity: Number(getComputedStyle(logo).opacity), animations: logo.getAnimations().length });
        }
        requestAnimationFrame(sample);
      }
      requestAnimationFrame(sample);
    });
    await app.evaluate(({ dialog }, selected) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [selected] }); }, workspace);
    await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
    await page.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 120000 });
    const status = await page.evaluate(() => window.yanxuDesktop.getStatus());
    assert.equal(status.phase, 'ready');
    assert.equal(status.workspaceRoot, fs.realpathSync(workspace));
    assert.ok(samples.length >= 2, 'actual native startup must render loading frames');
    assert.ok(samples.every((sample) => sample.animations === 1 && sample.opacity >= 0.47));
    const range = [Math.min(...samples.map((v) => v.opacity)), Math.max(...samples.map((v) => v.opacity))];
    assert.ok(range[1] - range[0] > 0.05, 'native opacity must actually change over time');
    const report = { ok: true, firstRunLogo: 'loaded from actual ASAR', loadingFrames: samples.length, opacityRange: range, startup: status.phase, workspace: 'isolated temporary folder', authorApp: 'untouched' };
    fs.writeFileSync(path.join(__dirname, 'native-animation.json'), JSON.stringify(report, null, 2) + '\n', 'utf8');
    console.log(JSON.stringify(report));
  } finally {
    if (app) await app.close();
    fs.rmSync(temp, { recursive: true, force: true });
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
