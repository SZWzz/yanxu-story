/** Export native app icons from the existing web launcher mark, without changing it.
 * Run: node scripts/render_desktop_icons.mjs (uses the existing Playwright install).
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(join(root, 'frontend/package.json'));
const { chromium } = require('playwright');
const original = readFileSync(join(root, 'frontend/public/icon-512.png'));
const output = join(root, 'desktop/assets');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch();
const images = new Map();
try {
  const page = await browser.newPage();
  for (const side of [16, 24, 32, 48, 64, 128, 256, 512, 1024]) {
    const encoded = await page.evaluate(async ({ data, side }) => {
      const image = new Image();
      const loaded = new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new Error('Project icon could not be decoded'));
      });
      image.src = `data:image/png;base64,${data}`;
      await loaded;
      if (image.naturalWidth !== 512 || image.naturalHeight !== 512) throw new Error('Expected the canonical 512px launcher icon');
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = side;
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0, side, side);
      return canvas.toDataURL('image/png').split(',')[1];
    }, { data: original.toString('base64'), side });
    images.set(side, Buffer.from(encoded, 'base64'));
  }
} finally {
  await browser.close();
}

const chunks = [];
for (const [type, side] of [['icp4', 16], ['icp5', 32], ['icp6', 64], ['ic07', 128], ['ic08', 256], ['ic09', 512], ['ic10', 1024]]) {
  const png = images.get(side);
  const header = Buffer.alloc(8);
  header.write(type, 0, 'ascii');
  header.writeUInt32BE(png.length + 8, 4);
  chunks.push(header, png);
}
const icns = Buffer.alloc(8);
icns.write('icns');
icns.writeUInt32BE(8 + chunks.reduce((sum, chunk) => sum + chunk.length, 0), 4);
writeFileSync(join(output, 'icon.icns'), Buffer.concat([icns, ...chunks]));

const sides = [16, 24, 32, 48, 64, 128, 256];
const directory = Buffer.alloc(6 + sides.length * 16);
directory.writeUInt16LE(1, 2);
directory.writeUInt16LE(sides.length, 4);
let offset = directory.length;
for (const [index, side] of sides.entries()) {
  const row = 6 + index * 16;
  const png = images.get(side);
  directory[row] = directory[row + 1] = side === 256 ? 0 : side;
  directory.writeUInt16LE(1, row + 4);
  directory.writeUInt16LE(32, row + 6);
  directory.writeUInt32LE(png.length, row + 8);
  directory.writeUInt32LE(offset, row + 12);
  offset += png.length;
}
writeFileSync(join(output, 'icon.ico'), Buffer.concat([directory, ...sides.map((side) => images.get(side))]));
writeFileSync(join(output, 'icon.png'), original);
console.log('Wrote desktop/assets/icon.{icns,ico,png} from frontend/public/icon-512.png');
