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
        await page.clock.install();
        await page.goto(bootUrl);
        assert.equal(await page.locator('.brand-name').textContent(), '砚叙');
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
        assert.ok(breath && breath.low >= 0.75 && breath.high - breath.low >= 0.1 && breath.high - breath.low <= 0.25, 'loading logo breathes without disappearing');
        assert.ok(breath.duration >= 2000, 'no rapid flashing');
        assert.equal(await page.locator('[data-role="path"]').isVisible(), false, 'loading stays visually quiet');
        assert.equal(await page.locator('[data-role="panel"]').getAttribute('aria-busy'), 'true');
        assert.equal(await page.locator('[data-role="title"]').isVisible(), false, 'normal startup does not show status headings');
        assert.equal(await page.locator('[data-role="lede"]').isVisible(), false, 'normal startup does not show service details');
        assert.equal(await page.locator('[data-role="panel"]').isVisible(), false, 'quiet startup leaves no empty status block');
        assert.equal(await page.getByRole('button', { name: '退出', exact: true }).count(), 1);
        if (evidence) await page.screenshot({ path: path.join(evidence, `loading-${colorScheme}-${viewport.width}.png`) });
        await page.emulateMedia({ reducedMotion: 'reduce' });
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0, 'reduced motion is static');
        await page.emulateMedia({ reducedMotion: 'no-preference' });

        await page.clock.fastForward(9000);
        assert.equal(await page.locator('[data-role="wait"]').isVisible(), true);
        assert.equal(await page.locator('[data-role="title"]').isVisible(), false);
        assert.equal(await page.locator('[data-role="lede"]').isVisible(), false);
        assert.match(await page.locator('[data-role="elapsed"]').textContent(), /9 秒/);
        await page.evaluate(() => window.bootTest.render({ phase: 'starting' }));
        await page.clock.fastForward(1000);
        assert.match(await page.locator('[data-role="elapsed"]').textContent(), /10 秒/);
        if (evidence) await page.screenshot({ path: path.join(evidence, `waiting-${colorScheme}-${viewport.width}.png`) });

        await page.evaluate(() => window.bootTest.render({ phase: 'error', workspaceRoot: '/tmp/' + '很长的工作区路径/'.repeat(15), error: { code: 'sidecar-exited', message: '本地服务启动失败。', detail: '详细原因：' + 'recovery detail '.repeat(100) } }));
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0, 'errors must stop loading animation');
        assert.equal(await page.locator('[data-role="panel"]').getAttribute('aria-busy'), 'false');
        assert.equal(await page.locator('[data-role="path"]').isVisible(), true);
        assert.equal(await page.locator('[data-role="wait"]').isVisible(), false);
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), false);
        assert.equal(await page.getByRole('button', { name: '重试', exact: true }).evaluate(button => button.getBoundingClientRect().bottom <= innerHeight), true, 'collapsed diagnostics keep recovery actions in the window');
        if (evidence) await page.screenshot({ path: path.join(evidence, `error-collapsed-${colorScheme}-${viewport.width}.png`), fullPage: true });
        await page.getByText('查看技术详情', { exact: true }).click();
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), true);
        await page.getByRole('button', { name: '重启本地服务', exact: true }).waitFor();
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'long diagnostics must not overflow');
        if (evidence) await page.screenshot({ path: path.join(evidence, `error-${colorScheme}-${viewport.width}.png`), fullPage: true });
        await page.getByRole('button', { name: '重试', exact: true }).click();
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 1, 'retry resumes loading feedback');
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), false);

        await page.evaluate(() => window.bootTest.render({ phase: 'first-run', defaultWorkspaceRoot: '/Users/author/我的故事' }));
        assert.equal(await logo.evaluate((img) => img.getAnimations().length), 0);
        const choices = page.locator('[data-role="actions"] button');
        assert.equal(await choices.count(), 2);
        assert.ok(await choices.evaluateAll((buttons) => buttons.every((button) => {
          const box = button.getBoundingClientRect();
          return box.height >= 44 && box.top >= 0 && box.bottom <= innerHeight;
        })), 'both folder choices must be fully visible and touch sized');
        const landscape = page.locator('[data-role="first-run-art"]');
        await landscape.waitFor({ state: 'visible', timeout: 2500 });
        await landscape.evaluate((image) => image.decode());
        assert.ok(await landscape.isVisible(), 'the first-run artwork works without the backend');
        assert.equal(await landscape.getAttribute('alt'), '');
        await page.evaluate(() => window.bootTest.render({
          phase: 'first-run', defaultWorkspaceRoot: '/Users/author/' + '很长的作品文件夹名称'.repeat(28),
        }));
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        assert.ok(await choices.first().evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight));
        await page.evaluate(() => window.bootTest.render({ phase: 'first-run', defaultWorkspaceRoot: '/Users/author/我的故事' }));
        const contrast = await page.evaluate(() => {
          const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
          const context = canvas.getContext('2d');
          const luminance = color => {
            context.clearRect(0, 0, 1, 1); context.fillStyle = color; context.fillRect(0, 0, 1, 1);
            const rgb = [...context.getImageData(0, 0, 1, 1).data].slice(0, 3).map(value => { const s = value / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
            return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
          };
          const ratio = (a, b) => { const l1 = luminance(a), l2 = luminance(b); return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05); };
          const body = getComputedStyle(document.body);
          const lede = getComputedStyle(document.querySelector('[data-role="lede"]'));
          const primary = getComputedStyle(document.querySelector('button[data-tone="primary"]'));
          return { secondary: ratio(lede.color, body.backgroundColor), primary: ratio(primary.color, primary.backgroundColor) };
        });
        assert.ok(contrast.secondary >= 4.5 && contrast.primary >= 4.5, JSON.stringify(contrast));
        await page.getByRole('button', { name: '使用这个位置' , exact: true }).waitFor();
        await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
        assert.equal(await page.evaluate(() => window.bootTest.confirmations), 1, 'workspace selection remains explicit');
        if (evidence) await page.screenshot({ path: path.join(evidence, `first-run-${colorScheme}-${viewport.width}.png`), fullPage: true });

        await page.evaluate(() => { window.yanxuDesktop.chooseWorkspace = async () => { throw new Error('picker refused'); }; });
        await page.getByRole('button', { name: '选择其他文件夹…', exact: true }).click();
        assert.equal(await page.locator('[data-role="lede"]').textContent(), '操作未能完成，请重试。');
        assert.equal(await page.locator('[data-role="detail"]').isVisible(), false);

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
        results.push({ colorScheme, viewport, contrast, passed: true });
        await page.close();
      }
    }
    const page = await browser.newPage();
    await page.goto(bootUrl);
    await page.getByRole('heading', { name: '这个页面只在桌面版里打开', exact: true }).waitFor();
    assert.equal(await page.locator('[data-role="logo"]').evaluate((img) => img.getAnimations().length), 0, 'no endless loading without desktop IPC');
    await page.close();
    const themed = await browser.newPage({ colorScheme: 'light' });
    await themed.goto(bootUrl + '?theme=dark');
    assert.equal(await themed.locator('html').getAttribute('data-theme'), 'dark');
    const darkPaper = await themed.locator('body').evaluate(body => getComputedStyle(body).backgroundColor);
    await themed.emulateMedia({ colorScheme: 'dark' });
    await themed.goto(bootUrl + '?theme=light');
    const lightPaper = await themed.locator('body').evaluate(body => getComputedStyle(body).backgroundColor);
    assert.notEqual(lightPaper, darkPaper, 'saved appearance overrides the opposite OS theme');
    await themed.close();
    const late = await browser.newPage();
    await late.addInitScript(() => {
      window.yanxuDesktop = { getStatus: () => new Promise(resolve => { window.resolveBoot = resolve; }), onStatus: callback => { window.emitBoot = callback; } };
    });
    await late.goto(bootUrl);
    await late.evaluate(() => { window.emitBoot({ phase: 'error', error: { message: '启动已失败' } }); window.resolveBoot({ phase: 'starting' }); });
    await late.getByRole('heading', { name: '工作区没有启动', exact: true }).waitFor();
    assert.equal(await late.locator('[data-role="logo"]').evaluate(img => img.getAnimations().length), 0, 'late getStatus cannot revive an obsolete loading state');
    await late.close();
    console.log(JSON.stringify({ ok: true, results, noDesktopBridge: 'static', phases: ['starting', 'error', 'first-run', 'stopping', 'ready', 'IPC recovery'], reducedMotion: 'passed' }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
