#!/usr/bin/env node
'use strict';

/**
 * Generates pixel-aligned macOS DMG background images (1x + 2x Retina)
 * matching the `maker-dmg` window size (640x400) and icon coordinates:
 *   - Yanxu Story.app: (180, 185)
 *   - /Applications:   (460, 185)
 *
 * Uses Playwright from `frontend/node_modules` (already installed for browser
 * tests) so text antialiasing and vector shapes render crisply without adding
 * any image library dependency.
 */

const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(require.resolve('playwright', {
  paths: [path.resolve(__dirname, '../../frontend')],
}));

const WIDTH = 640;
const HEIGHT = 400;
const LEFT_X = 180;
const RIGHT_X = 460;
const ICON_Y = 185;
const ASSETS_DIR = path.resolve(__dirname, '../assets');

const HTML = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: ${WIDTH}px;
    height: ${HEIGHT}px;
    overflow: hidden;
    background: transparent;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "SF Pro Text", "Helvetica Neue", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .canvas {
    position: relative;
    width: ${WIDTH}px;
    height: ${HEIGHT}px;
    background:
      radial-gradient(480px 260px at 50% 42%, rgba(255, 255, 255, 0.92), rgba(244, 246, 248, 0) 72%),
      linear-gradient(180deg, #f8f9fb 0%, #eef1f4 100%);
  }
  .header {
    position: absolute;
    top: 44px;
    left: 0;
    right: 0;
    text-align: center;
    font-size: 13px;
    font-weight: 500;
    letter-spacing: 0.14em;
    color: #5b6874;
  }
  .ring {
    position: absolute;
    top: ${ICON_Y - 58}px;
    width: 116px;
    height: 116px;
    border-radius: 26px;
    background: rgba(255, 255, 255, 0.56);
    border: 1px solid rgba(91, 104, 116, 0.14);
    box-shadow: 0 10px 26px rgba(45, 58, 70, 0.05);
  }
  .ring.left { left: ${LEFT_X - 58}px; }
  .ring.right {
    left: ${RIGHT_X - 58}px;
    background: rgba(255, 255, 255, 0.34);
    border-style: dashed;
    border-color: rgba(91, 104, 116, 0.24);
    box-shadow: none;
  }
  .arrow {
    position: absolute;
    top: ${ICON_Y - 18}px;
    left: 268px;
    width: 104px;
    height: 36px;
  }
  .caption {
    position: absolute;
    bottom: 52px;
    left: 0;
    right: 0;
    text-align: center;
    font-size: 12.5px;
    font-weight: 400;
    letter-spacing: 0.03em;
    color: #63707d;
  }
  .sub {
    position: absolute;
    bottom: 28px;
    left: 0;
    right: 0;
    text-align: center;
    font-size: 11px;
    color: #8b96a2;
    letter-spacing: 0.04em;
  }
</style>
</head>
<body>
  <div class="canvas">
    <div class="header">砚叙 · YANXU STORY</div>
    <div class="ring left"></div>
    <div class="ring right"></div>
    <svg class="arrow" viewBox="0 0 104 36" fill="none" xmlns="http://www.w3.org/2000/svg">
      <line x1="8" y1="18" x2="90" y2="18" stroke="#7d8c99" stroke-width="2" stroke-linecap="round" stroke-dasharray="4 6" />
      <path d="M82 9L93 18L82 27" stroke="#5b6874" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
    <div class="caption">将左侧「Yanxu Story」拖入右侧「Applications」即可完成安装</div>
    <div class="sub">Local-first narrative writing workspace</div>
  </div>
</body>
</html>`;

async function main() {
  fs.mkdirSync(ASSETS_DIR, { recursive: true });
  const browser = await chromium.launch();
  try {
    for (const { scale, file } of [
      { scale: 1, file: 'dmg-background.png' },
      { scale: 2, file: 'dmg-background@2x.png' },
    ]) {
      const context = await browser.newContext({
        viewport: { width: WIDTH, height: HEIGHT },
        deviceScaleFactor: scale,
      });
      const page = await context.newPage();
      await page.setContent(HTML, { waitUntil: 'load' });
      const target = path.join(ASSETS_DIR, file);
      await page.screenshot({ path: target, type: 'png' });
      await context.close();
      console.log(`wrote ${target} (${WIDTH * scale}x${HEIGHT * scale})`);
    }
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error && error.stack ? error.stack : error);
  process.exitCode = 1;
});
