import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * Guards main plan §4's prohibitions mechanically, so a future port cannot smuggle
 * demo scaffolding, paid glyphs or an animation dependency back in.
 */

// Vitest runs with the frontend package as cwd. import.meta.url is unreliable
// under the jsdom environment, so anchor on cwd instead.
const SRC = join(process.cwd(), 'src');

const SELF = 'third-party.guard.test.ts';

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    // This file necessarily names the forbidden strings it guards against.
    if (entry === SELF) return [];
    return /\.(ts|tsx|css)$/.test(entry) ? [full] : [];
  });
}

/**
 * The forbidden names legitimately appear in the ADAPTATION comments that explain
 * what was removed, so the scan strips comments and matches code only.
 * Deliberately simple: it does not parse, so a forbidden name hidden inside a
 * string literal would still be caught while one split across lines is not.
 */
function stripComments(text: string, file: string): string {
  const withoutBlock = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/<!--[\s\S]*?-->/g, '');
  return file.endsWith('.css') ? withoutBlock : withoutBlock.replace(/(^|\s)\/\/.*$/gm, '$1');
}

const files = sourceFiles(SRC);
const codeOf = (file: string) => stripComments(readFileSync(file, 'utf8'), file);

/** Strings that must never appear in shipped frontend source. */
const FORBIDDEN: Array<[string, string]> = [
  ['@central-icons-react', 'paid icon set (needs CENTRAL_LICENSE_KEY)'],
  ['glimm', 'WebGL sweep dependency tied to the upsell demo'],
  ['gsap', 'animation library the plan does not require'],
  ['ScrollTrigger', 'scroll-triggered reveal, wrong model for a panel'],
  ['use client', 'RSC directive, meaningless under Vite'],
  ['scoopdata.io', 'beautiful-ui demo source'],
  ['marketbasket.io', 'beautiful-ui demo source'],
  ['trends.google.com', 'beautiful-ui demo source'],
  ['AUTO_STEPS', 'beautiful-ui self-running walkthrough'],
  ['celebrate(', 'beautiful-ui paid-model sweep'],
  ['DEFAULT_RECENTS', 'beautiful-ui fake chat list'],
  ['IconPopsicle', 'beautiful-ui demo brand mark'],
];

describe('third-party import guard', () => {
  it('scans a non-empty source tree', () => {
    expect(files.length).toBeGreaterThan(5);
  });

  it('still detects a violation once comments are stripped', () => {
    // Without this the stripper could silently neuter the whole guard.
    const planted = '/* glimm removed */ import { createShader } from "glimm";\n';
    expect(stripComments(planted, 'Planted.tsx')).toContain('glimm');
    expect(stripComments('/* @central-icons-react is paid */', 'Ok.tsx')).not.toContain('central');
  });

  for (const [needle, why] of FORBIDDEN) {
    it(`has no "${needle}" (${why})`, () => {
      const hits = files.filter((file) => codeOf(file).includes(needle)).map((file) => relative(SRC, file));
      expect(hits).toEqual([]);
    });
  }
});

describe('rendering boundary', () => {
  it('keeps dangerouslySetInnerHTML to the sanitized preview consumers', () => {
    // Anything else injecting markup would bypass domain/preview.ts's sanitizer.
    // node's relative() yields backslashes on Windows, so the comparison is made on
    // POSIX separators — otherwise this guard fails on a machine that ships nothing wrong.
    // 0.6.0 F04 第 3 片起有第二个使用者：Agent 回复正文（Timeline 的 AnswerBody）——
    // 它注入的是 `renderPreview` 的产物，与文稿预览同一条 marked → DOMPurify 管线。
    // 再加使用者必须在这里点名，并带一份真把危险载荷挡在外面的判据。
    const users = files
      .filter((file) => codeOf(file).includes('dangerouslySetInnerHTML'))
      .map((file) => relative(SRC, file).replaceAll('\\', '/'));
    // 2026-11-23 审计 P3-1：`AnswerBody` 从 `Timeline.tsx` 搬到 `timeline/AnswerCard.tsx`，
    // 使用者名单跟着搬 —— 注入的仍是 `renderPreview` 的产物，管线没变。
    expect(users).toEqual(['components/editor/MarkdownPreview.tsx', 'features/agent/timeline/AnswerCard.tsx']);
  });

  it('ships no remote font, script or stylesheet URL', () => {
    const REMOTE = /fonts\.googleapis|fonts\.gstatic|cdn\.jsdelivr|unpkg\.com|cdnjs\.cloudflare|@import url\(/;
    const hits = files
      .filter((file) => !file.endsWith('.test.ts') && !file.endsWith('.test.tsx'))
      .filter((file) => REMOTE.test(codeOf(file)))
      .map((file) => relative(SRC, file));
    expect(hits).toEqual([]);
  });
});

describe('component-library provenance', () => {
  it('records the source of every ported component', () => {
    const documented = files.filter((file) => {
      const text = readFileSync(file, 'utf8');
      return text.includes('beautiful-ui') || text.includes('react-bits');
    });
    // SidebarNav, PromptBar, Button, Switch, Chip, StatusPill, SegmentedControl,
    // PanelReveal, the token sheet and lib/utils all carry provenance.
    expect(documented.length).toBeGreaterThanOrEqual(10);
  });

  it('keeps the paid-icon and demo dependencies out of the lockfile too', () => {
    const lock = readFileSync(join(process.cwd(), 'package-lock.json'), 'utf8');
    for (const [needle] of FORBIDDEN.slice(0, 4)) {
      expect(lock).not.toContain(needle);
    }
  });
});
