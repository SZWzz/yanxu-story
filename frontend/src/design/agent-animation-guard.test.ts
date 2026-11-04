import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = join(process.cwd(), 'src');
const css = readFileSync(join(SRC, 'design/globals.css'), 'utf8');

describe('Agent 对话动效使用已定义的关键帧', () => {
  for (const name of ['fade-in', 'fade-up', 'agent-activity-shimmer', 'agent-pixel-on']) {
    it(`${name} 有对应的 CSS keyframes`, () => {
      expect(css).toMatch(new RegExp(`@keyframes\\s+${name.replaceAll('-', '\\-')}\\b`));
    });
  }
});
