import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 根级错误兜底（2026-11-22 审计 P2-5）。
 *
 * 原来只有懒加载面被 `LazyFeatureRegion` 包住；`ProjectShell` / `AgentWorkspace` /
 * `Timeline` 自己抛错会整页白屏。这条守卫钉住"根上有一层"这件事 ——
 * 真正的渲染行为由 `ErrorBoundary.test.tsx` 验。
 */

const SRC = join(process.cwd(), 'src');

describe('根级错误兜底', () => {
  it('App 用 ErrorBoundary 包住 ProjectShell', () => {
    const app = readFileSync(join(SRC, 'App.tsx'), 'utf8');
    expect(app).toContain("from './shell/ErrorBoundary'");
    expect(app).toMatch(/<ErrorBoundary[\s\S]{0,400}<ProjectShell/);
  });

  it('兜底界面给出可读说明与出口，不只写"出错了"', () => {
    const boundary = readFileSync(join(SRC, 'shell', 'ErrorBoundary.tsx'), 'utf8');
    expect(boundary).toContain('role="alert"');
    expect(boundary).toContain('error.message');
    expect(boundary).toContain('返回工作区');
  });
});
