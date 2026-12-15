import { describe, expect, it } from 'vitest';

import { ENTITY_KIND_LEGEND, entityKindGlyphClass } from './graphVisuals';

/**
 * 类别不能只靠颜色（2026-12-14 评审）。
 *
 * 画布上的标记只有 6px；色觉障碍的作者需要第二个通道。这里钉住"五桶形状两两不同"，
 * 而不是钉某个 Tailwind 字符串的具体拼法。
 */
describe('entityKindGlyphClass', () => {
  const kinds = ['character', 'place', 'organization', 'object', 'world'] as const;
  const shapeOf = (kind: string) => {
    const value = entityKindGlyphClass(kind);
    if (value.includes('rotate-45')) return 'diamond';
    if (value.includes('h-1')) return 'bar';
    if (value.includes('border') && value.includes('bg-transparent')) return 'ring';
    if (value.includes('rounded-none')) return 'square';
    return 'circle';
  };

  it('gives every material bucket a distinct shape, not just a color', () => {
    const shapes = kinds.map(shapeOf);
    expect(new Set(shapes).size).toBe(kinds.length);
  });

  it('covers alias kinds used by the story model', () => {
    expect(shapeOf('location')).toBe(shapeOf('place'));
    expect(shapeOf('faction')).toBe(shapeOf('organization'));
    expect(shapeOf('term')).toBe(shapeOf('object'));
    expect(shapeOf('world_rule')).toBe(shapeOf('world'));
  });

  it('keeps the legend wired to the same five shapes', () => {
    expect(ENTITY_KIND_LEGEND.map((entry) => entry.kind)).toEqual([...kinds]);
    for (const entry of ENTITY_KIND_LEGEND) {
      expect(entityKindGlyphClass(entry.kind)).toBeTruthy();
    }
  });
});
