import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = join(process.cwd(), 'src');
const css = readFileSync(join(SRC, 'design/globals.css'), 'utf8');
const entityDetail = readFileSync(join(SRC, 'features/story/EntityDetailPanel.tsx'), 'utf8');
const entityTitleTag = entityDetail.match(/<h2\b(?=[^>]*title=\{entity\.name\})[^>]*>/)?.[0] ?? '';
const relationSummary = entityDetail.split('data-testid="entity-relations-summary"')[1]?.split('</section>')[0] ?? '';

function firstFontFamily(token: 'sans' | 'mono'): string {
  const declaration = css.match(new RegExp(`--font-${token}\\s*:\\s*([\\s\\S]*?);`))?.[1];
  if (!declaration) throw new Error(`Missing --font-${token} declaration`);
  return declaration.split(',')[0].trim().replace(/^['"]|['"]$/g, '');
}

describe('Figma typography', () => {
  it('uses Noto Sans SC before platform fallbacks for interface text', () => {
    expect(firstFontFamily('sans')).toBe('Noto Sans SC');
  });

  it('uses JetBrains Mono before platform fallbacks for code text', () => {
    expect(firstFontFamily('mono')).toBe('JetBrains Mono');
  });

  it('renders the story detail title with Figma bold weight', () => {
    expect(entityTitleTag).toMatch(/text-\[17px\]\s+font-bold/);
  });

  it('matches Figma 204 association labels and values without bold weight', () => {
    expect(relationSummary.match(/<dt className="w-16 shrink-0 text-ink">/g)).toHaveLength(4);
    expect(relationSummary.match(/<dd className="[^"]*text-\[11px\][^"]*text-ink-3[^"]*">/g)).toHaveLength(4);
    expect(relationSummary).not.toMatch(/<(?:dt|dd)\b[^>]*font-(?:bold|semibold)/);
  });
});
