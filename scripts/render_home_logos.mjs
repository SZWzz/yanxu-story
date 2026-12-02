/**
 * 重新生成首页 logo：`frontend/public/logo.svg` 与 `logo-dark.svg`。
 *
 *   node scripts/render_home_logos.mjs
 *
 * 为什么需要它：这两张原本是 705×820 的 base64 PNG 塞进 SVG（487KB / 357KB），
 * 而首页两张都用 `dark:hidden` / `dark:block` 切换 —— CSS 隐藏不阻止下载，于是
 * **两张都下**，占首屏传输 921KB 里的 622KB（2026-11-22 审计 P1-2）。
 *
 * 做法：从 `frontend/brand/yanxu-logo-lockup{,-dark}.png`（705×820 原图）缩到
 * 480×558（首页实际显示 240×279，2× 够用），编码成 WebP 再内嵌回 SVG。
 * 实测 56KB / 64KB，比原图小 85%，且仍是矢量容器 + 可缩放。
 *
 * 用 Playwright 已装的 Chromium 做缩放与编码，不引入新依赖、不联网。
 * 每一张都做像素校验：尺寸对不等于画对（`render_brand_icons.mjs` 踩过这个坑）。
 */

import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { readFileSync, writeFileSync } from 'node:fs';

const require = createRequire(join(dirname(fileURLToPath(import.meta.url)), '..', 'frontend', 'package.json'));
const { chromium } = require('playwright');

const repoRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const brandDir = join(repoRoot, 'frontend', 'brand');
const publicDir = join(repoRoot, 'frontend', 'public');

/** 首页显示 240×279（`w-[clamp(184px,22vw,240px)]`），2× 给高分屏。 */
const TARGET_WIDTH = 480;
const TARGET_HEIGHT = Math.round(TARGET_WIDTH * 820 / 705);

const SOURCES = [
  { source: 'yanxu-logo-lockup.png', output: 'logo.svg', title: '砚叙故事台 · Yanxu Story', desc: 'The original transparent Yanxu Story logo lockup.' },
  { source: 'yanxu-logo-lockup-dark.png', output: 'logo-dark.svg', title: '砚叙故事台 · Yanxu Story（深色）', desc: 'The dark-surface Yanxu Story logo lockup.' },
];

const browser = await chromium.launch();
const page = await browser.newPage();

for (const { source, output, title, desc } of SOURCES) {
  const base64 = readFileSync(join(brandDir, source)).toString('base64');
  const result = await page.evaluate(async ({ base64, width, height }) => {
    const image = new Image();
    image.src = `data:image/png;base64,${base64}`;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    context.imageSmoothingEnabled = true;
    context.imageSmoothingQuality = 'high';
    context.drawImage(image, 0, 0, width, height);
    const webp = canvas.toDataURL('image/webp', 0.92);
    // 像素校验：透明底上必须真的画了东西，且不是一整块纯色。
    const pixels = context.getImageData(0, 0, width, height).data;
    let opaque = 0;
    const colors = new Set();
    for (let index = 0; index < pixels.length; index += 4) {
      if (pixels[index + 3] > 16) {
        opaque += 1;
        if (colors.size < 64) colors.add(`${pixels[index]},${pixels[index + 1]},${pixels[index + 2]}`);
      }
    }
    return { webp, opaqueRatio: opaque / (width * height), distinctColors: colors.size };
  }, { base64, width: TARGET_WIDTH, height: TARGET_HEIGHT });

  if (result.opaqueRatio < 0.05) {
    throw new Error(`${source}: 只有 ${(result.opaqueRatio * 100).toFixed(1)}% 不透明像素，画错了`);
  }
  if (result.distinctColors < 8) {
    throw new Error(`${source}: 只有 ${result.distinctColors} 种颜色，像一整块纯色`);
  }

  const webpBase64 = result.webp.split(',')[1];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${TARGET_WIDTH} ${TARGET_HEIGHT}" width="${TARGET_WIDTH}" height="${TARGET_HEIGHT}" role="img" aria-labelledby="yanxu-home-title yanxu-home-desc">
  <title id="yanxu-home-title">${title}</title>
  <desc id="yanxu-home-desc">${desc}</desc>
  <image href="data:image/webp;base64,${webpBase64}" x="0" y="0" width="${TARGET_WIDTH}" height="${TARGET_HEIGHT}" preserveAspectRatio="none" />
</svg>
`;
  writeFileSync(join(publicDir, output), svg);
  const kb = Math.round(Buffer.byteLength(svg) / 1024);
  console.log(`${output}: ${TARGET_WIDTH}×${TARGET_HEIGHT}, ${kb}KB, 不透明 ${(result.opaqueRatio * 100).toFixed(0)}%, ${result.distinctColors} 色`);
}

await browser.close();
