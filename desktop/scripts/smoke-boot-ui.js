'use strict';

// Render the real offline boot page. Only the desktop IPC boundary is replaced;
// no workspace, engine, provider, or author settings are opened by this check.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(require.resolve('playwright', { paths: [path.resolve(__dirname, '../../frontend')] }));

async function main() {
  const evidenceIndex = process.argv.indexOf('--evidence');
  const evidence = evidenceIndex < 0 ? null : path.resolve(process.argv[evidenceIndex + 1]);
  if (evidence) fs.mkdirSync(evidence, { recursive: true });
  const browser = await chromium.launch();
  const results = [];
  const bootUrl = pathToFileURL(path.resolve(__dirname, '../ui/boot.html')).href;
  try {
    for (const colorScheme of ['light', 'dark']) {
      for (const viewport of [{ width: 1280, height: 860 }, { width: 440, height: 520 }]) {
        const page = await browser.newPage({ viewport, colorScheme, reducedMotion: 'no-preference' });
        const errors = [];
        page.on('pageerror', (error) => errors.push(error.message));
        await page.addInitScript(() => {
          window.bootTest = { phase: 'starting', fail: false, quit: 0, confirmations: 0 };
          window.yanxuDesktop = {
            getStatus: async () => {
              if (window.bootTest.fail) throw new Error('IPC refused');
              return { phase: window.bootTest.phase, workspaceRoot: '/tmp/author workspace' };
            },
            onStatus: (fn) => { window.bootTest.render = fn; },
            quit: async () => { window.bootTest.quit++; },
            chooseWorkspace: async () => { window.bootTest.confirmations++; },
            confirmDefaultWorkspace: async () => { window.bootTest.confirmations++; },
            retryBoot: async () => window.bootTest.render({ phase: 'starting' }),
            restartServer: async () => window.bootTest.render({ phase: 'starting' }),
            switchWorkspace: async () => window.bootTest.render({ phase: 'first-run' }),
          };
        });
        await page.goto(bootUrl);
        const logo = page.locator('[data-role="logo"]');
        await logo.waitFor({ state: 'visible', timeout: 3000 });
        assert.equal(await logo.evaluate((img) => img.complete && img.naturalWidth > 0), true, 'real project logo must load offline');
        const breath = await logo.evaluate((img) => {
          const animations = img.getAnimations();
          const animation = animations[0];
          if (!animation) return null;
          animation.pause();
          animation.currentTime = 0;
          const low = Number(getComputedStyle(img).opacity);
          animation.currentTime = animation.effect.getTiming().duration / 2;
          const high = Number(getComputedStyle(img).opacity);
          return { low, high, duration: animation.effect.getTiming().duration };
        });
        assert.ok(breath && breath.low >= 0.4 && breath.high - breath.low >= 0.2, 'loading logo breathes without disappearing');
        assert.ok(breath.duration >= 2000, 'no rapid flashing');
        assert.equal(await page.locator('[data-role="path"]').isVisible(), false, 'loading stays visually quiet');
        assert.equal(await page.locator('[data-role="panel"]').getAttribute('aria-busy'), 'true');
        assert.equal(await page.getByRole('button', { name: '退出', exact: true }).count(), 1);
        if (evidence) await page.screenshot({ path: path.join(evidence, `loading-${colorScheme}-${viewport.width}.png`) });
        await page.emulateMedia({ reducedMotion: 'reduce' });
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0, 'reduced motion is static');
        await page.emulateMedia({ reducedMotion: 'no-preference' });

        await page.evaluate(() => window.bootTest.render({ phase: 'error', workspaceRoot: '/tmp/' + '很长的工作区路径/'.repeat(15), error: { code: 'sidecar-exited', message: '本地引擎启动失败。', detail: '详细原因：' + 'recovery detail '.repeat(100) } }));
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0, 'errors must stop loading animation');
        assert.equal(await page.locator('[data-role="panel"]').getAttribute('aria-busy'), 'false');
        assert.equal(await page.locator('[data-role="path"]').isVisible(), true);
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), true);
        await page.getByRole('button', { name: '重启本地引擎', exact: true }).waitFor();
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'long diagnostics must not overflow');
        if (evidence) await page.screenshot({ path: path.join(evidence, `error-${colorScheme}-${viewport.width}.png`), fullPage: true });
        await page.getByRole('button', { name: '重试', exact: true }).click();
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 1, 'retry resumes loading feedback');
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), false);

        await page.evaluate(() => window.bootTest.render({ phase: 'first-run', defaultWorkspaceRoot: '<HOME>/我的故事' }));
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0);
        await page.getByRole('button', { name: '使用这个位置', exact: true }).waitFor();
        await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
        assert.equal(await page.evaluate(() => window.bootTest.confirmations), 1, 'workspace selection remains explicit');
        if (evidence) await page.screenshot({ path: path.join(evidence, `first-run-${colorScheme}-${viewport.width}.png`), fullPage: true });

        for (const phase of ['stopping', 'ready']) {
          await page.evaluate((phase) => window.bootTest.render({ phase }), phase);
          assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0);
        }
        await page.getByRole('button', { name: '退出', exact: true }).click();
        assert.equal(await page.evaluate(() => window.bootTest.quit), 1);

        await page.evaluate(() => { window.bootTest.fail = true; });
        await page.evaluate(() => boot());
        await page.getByRole('heading', { name: '无法连接桌面工作区', exact: true }).waitFor();
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0);
        await page.evaluate(() => { window.bootTest.fail = false; window.bootTest.phase = 'starting'; });
        await page.getByRole('button', { name: '重新连接', exact: true }).click();
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 1);
        assert.deepEqual(errors, []);
        results.push({ colorScheme, viewport, passed: true });
        await page.close();
      }
    }
    const page = await browser.newPage();
    await page.goto(bootUrl);
    await page.getByRole('heading', { name: '这个页面只在桌面版里打开', exact: true }).waitFor();
    assert.equal(await page.locator('[data-role="logo"]').evaluate((img) => img.getAnimations().length), 0, 'no endless loading without desktop IPC');
    await page.close();
    console.log(JSON.stringify({ ok: true, results, noDesktopBridge: 'static', phases: ['starting', 'error', 'first-run', 'stopping', 'ready', 'IPC recovery'], reducedMotion: 'passed' }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
