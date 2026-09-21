/**
 * Render the raster brand icons: `frontend/brand/icon-master.svg` for the launcher
 *
 * sizes and `frontend/public/favicon.svg` for the tab sizes. The PNGs are generated, not hand-edited: the master SVG is the only place the mark
 * exists in raster form, and a size ladder nobody can regenerate is a liability. Sizes
 * are fixed by `docs/brand-guidelines.md` and asserted by
 * `tests/test_032_branding.py::test_032_raster_assets_are_the_declared_sizes`.
 *
 *   node scripts/render_brand_icons.mjs
 *
 * Uses the Chromium Playwright already installed for the browser gate, so this needs no
 * new dependency and no network.
 *
 * The mark is rasterized through a canvas rather than by screenshotting a page: a first
 * attempt did that and wrote five perfectly-sized PNGs of a broken-image icon, because a
 * `file://` <img> will not load inside a `setContent()` document. Correct dimensions are
 * not evidence of a correct picture, so every render here is checked pixel-wise before it
 * is written out.
 */

import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { readFileSync, writeFileSync } from 'node:fs';

const require = createRequire(join(dirname(fileURLToPath(import.meta.url)), '..', 'frontend', 'package.json'));
const { chromium } = require('playwright');

const repoRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const SOURCES = {
  // The full mark for the launcher/PWA sizes, and the simplified browser mark for the
  // tab sizes: three text lines turn to mush at 16px, so the small ladder is rendered
  // from the artwork that was drawn for that size.
  master: join(repoRoot, 'frontend', 'brand', 'icon-master.svg'),
  small: join(repoRoot, 'frontend', 'public', 'favicon.svg'),
};
const outputDir = join(repoRoot, 'frontend', 'public');

const BRAND_BLUE = [37, 99, 235];

const RASTER_SIZES = [
  { file: 'favicon-16.png', size: 16, source: 'small' },
  { file: 'favicon-32.png', size: 32, source: 'small' },
  { file: 'apple-touch-icon.png', size: 180, source: 'master' },
  { file: 'icon-192.png', size: 192, source: 'master' },
  { file: 'icon-512.png', size: 512, source: 'master' },
];

/** The sources carry no intrinsic size; a canvas needs one to rasterize against. */
function sized(svg, size) {
  const stripped = svg.replace(/(<svg[^>]*?)\s(?:width|height)="[^"]*"/g, '$1');
  return stripped.replace('<svg ', `<svg width="${size}" height="${size}" `);
}

const browser = await chromium.launch();
const page = await browser.newPage();

for (const { file, size, source } of RASTER_SIZES) {
  const svg = sized(readFileSync(SOURCES[source], 'utf-8'), size);
  const result = await page.evaluate(
    async ({ svg, side }) => {
      const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
      const image = new Image();
      image.width = side;
      image.height = side;
      const loaded = new Promise((resolve, reject) => {
        image.onload = () => resolve(true);
        image.onerror = () => reject(new Error('the master SVG failed to rasterize'));
      });
      image.src = url;
      await loaded;
      const canvas = document.createElement('canvas');
      canvas.width = side;
      canvas.height = side;
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0, side, side);
      URL.revokeObjectURL(url);
      const { data } = context.getImageData(0, 0, side, side);
      const colours = new Set();
      let paperPixels = 0;
      for (let index = 0; index < data.length; index += 4) {
        colours.add(`${data[index]},${data[index + 1]},${data[index + 2]},${data[index + 3]}`);
        if (Math.abs(data[index] - 248) < 12 && Math.abs(data[index + 1] - 250) < 12 && Math.abs(data[index + 2] - 252) < 12) {
          paperPixels += 1;
        }
      }
      return {
        dataUrl: canvas.toDataURL('image/png'),
        distinctColours: colours.size,
        paperPixels,
        corner: [data[0], data[1], data[2], data[3]],
        natural: [image.naturalWidth, image.naturalHeight],
      };
    },
    { svg, side: size },
  );

  const [red, green, blue] = result.corner;
  if (Math.abs(red - BRAND_BLUE[0]) > 6 || Math.abs(green - BRAND_BLUE[1]) > 6 || Math.abs(blue - BRAND_BLUE[2]) > 6) {
    throw new Error(`${file}: the tile corner is ${result.corner}, not StoryIDE blue ${BRAND_BLUE}`);
  }
  // A blank tile would pass the corner check, so the paper area has to be there too.
  // The page covers ~24% of the mark; anything under 2% means the artwork did not draw.
  const paperShare = result.paperPixels / (size * size);
  if (result.distinctColours < 8 || paperShare < 0.02) {
    throw new Error(
      `${file}: rendered ${result.distinctColours} colours and ${(paperShare * 100).toFixed(1)}% paper — that is not the mark`,
    );
  }

  writeFileSync(join(outputDir, file), Buffer.from(result.dataUrl.split(',')[1], 'base64'));
  console.log(
    `wrote frontend/public/${file} (${size}x${size}, ${result.distinctColours} colours, ${(paperShare * 100).toFixed(1)}% paper)`,
  );
}

await browser.close();
