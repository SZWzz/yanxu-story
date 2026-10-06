import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  MATERIAL_TYPE_COLOR_TOKENS,
  MATERIAL_TYPE_ICONS,
  materialTypeColorClass,
  materialTypeIcon,
} from './materialTypeVisuals';

const css = readFileSync(join(process.cwd(), 'src/design/globals.css'), 'utf8');
const definedColors = new Set(
  [...css.matchAll(/--color-([a-z0-9-]+)\s*:/g)].map((match) => match[1]),
);

describe('materialTypeVisuals', () => {
  it('白名单里的每个图标都真的能画出来', () => {
    for (const row of MATERIAL_TYPE_ICONS) {
      expect(materialTypeIcon(row.value), row.value).toBeTruthy();
    }
  });

  it('表外的图标值不猜：返回 null', () => {
    expect(materialTypeIcon('dragon')).toBeNull();
    expect(materialTypeIcon(null)).toBeNull();
    expect(materialTypeIcon(undefined)).toBeNull();
  });

  it('每个颜色令牌都在色板里真有对应色类', () => {
    for (const row of MATERIAL_TYPE_COLOR_TOKENS) {
      expect(definedColors.has(row.value), row.value).toBe(true);
      expect(materialTypeColorClass(row.value), row.value).toBeTruthy();
    }
  });

  it('表外的颜色令牌不猜：返回 null', () => {
    expect(materialTypeColorClass('ultraviolet')).toBeNull();
    expect(materialTypeColorClass('')).toBeNull();
  });
});
