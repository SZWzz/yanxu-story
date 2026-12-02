import { readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 首屏资产预算（2026-11-22 审计 P1-2）。
 *
 * 为什么要有这条：`logo.svg` / `logo-dark.svg` 曾经是 705×820 的 base64 PNG 塞进 SVG
 * （487KB / 357KB），而首页两张都用 `dark:hidden` / `dark:block` 切换 —— CSS 隐藏不阻止
 * 下载，于是**两张都下**，占首屏传输 921KB 里的 622KB（68%），比全部 JS 加起来还多。
 *
 * 这条守卫钉两件事：
 *   1. 单张 logo 不超过预算（超了就是又有人把大图塞回来了）；
 *   2. 首页两张 logo 里，非当前主题的那张必须 `loading="lazy"` —— 实测 Chromium 对
 *      `display:none` 的 lazy 图不发请求，切主题时才拉。
 */

const PUBLIC = join(process.cwd(), 'public');
const SRC = join(process.cwd(), 'src');

/** 单张 logo 的字节预算。480×558 的 WebP 实测 56–64KB，留一倍余量。 */
const LOGO_BUDGET_BYTES = 120 * 1024;

const LOGOS = ['logo.svg', 'logo-dark.svg'];

describe('首屏 logo 预算', () => {
  for (const name of LOGOS) {
    it(`${name} 不超过 ${LOGO_BUDGET_BYTES / 1024}KB`, () => {
      const size = statSync(join(PUBLIC, name)).size;
      expect(
        size,
        `${name} 是 ${Math.round(size / 1024)}KB，超过 ${LOGO_BUDGET_BYTES / 1024}KB 预算。` +
          '重新生成：node scripts/render_home_logos.mjs',
      ).toBeLessThanOrEqual(LOGO_BUDGET_BYTES);
    });
  }

  it('首页两张 logo 都带 loading="lazy"，非当前主题那张不会白下', () => {
    const source = readFileSync(join(SRC, 'shell', 'AgentWorkspace.tsx'), 'utf8');
    for (const name of LOGOS) {
      const tag = source
        .split('\n')
        .findIndex((line) => line.includes(`/static/${name}`));
      expect(tag, `AgentWorkspace.tsx 里找不到 ${name}`).toBeGreaterThanOrEqual(0);
      // 属性可能跨行：取这一处 img 标签的整段。
      const start = source.lastIndexOf('<img', source.indexOf(`/static/${name}`));
      const end = source.indexOf('/>', source.indexOf(`/static/${name}`));
      const element = source.slice(start, end);
      expect(element, `${name} 的 <img> 缺 loading="lazy"`).toContain('loading="lazy"');
    }
  });
});

/**
 * PWA 启动底色必须等于浅色主题的 `--canvas`（2026-11-22 审计 P2-6）。
 *
 * 旧值 `#F8F4E9` 是上一版米色，与当前墨青 canvas `oklch(0.943 0.004 205)`（#E9EDED）
 * 差着一整个色系：PWA 冷启动会先闪一块奶油色再跳到界面。
 */
describe('PWA 启动底色', () => {
  it('manifest 的 background_color 等于浅色 canvas', () => {
    const manifest = JSON.parse(readFileSync(join(PUBLIC, 'manifest.json'), 'utf8')) as {
      background_color: string;
    };
    // `--canvas` 在 globals.css 里是 `var(--neutral-canvas)` = oklch(0.943 0.004 205)。
    // 这个 hex 由 oklch → sRGB 换算得出，不是手挑的近似色。
    expect(manifest.background_color.toUpperCase()).toBe('#E9EDED');
  });
});

/**
 * 2026-11-23 审计 P2-4：`prefers-reduced-transparency` 在当前 Chromium 里不生效。
 *
 * 规格（PRODUCT.md）要求尊重它，所以 CSS 保留；但**不能**让人以为它已经生效 ——
 * 注释必须写明"前向兼容"，且遮罩的默认不透明度要自己够清楚。
 */
describe('减少透明度的前向兼容', () => {
  it('CSS 保留媒体查询，并写明当前浏览器不支持', () => {
    const css = readFileSync(join(process.cwd(), 'src', 'design', 'globals.css'), 'utf8');
    expect(css).toContain('prefers-reduced-transparency: reduce');
    expect(css, '注释里没写明这是前向兼容').toMatch(/当前 Chromium 不支持|前向兼容/);
  });

  it('文稿树遮罩的默认不透明度不低于 50%', () => {
    const dock = readFileSync(join(process.cwd(), 'src', 'shell', 'DocumentDock.tsx'), 'utf8');
    const match = dock.match(/dock-tree-scrim[\s\S]{0,400}?bg-canvas\/(\d+)/);
    expect(match, '找不到遮罩的 bg-canvas/NN').toBeTruthy();
    expect(Number(match![1]), `遮罩只有 ${match![1]}% 不透明`).toBeGreaterThanOrEqual(50);
  });
});
