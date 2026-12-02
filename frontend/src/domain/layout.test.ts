import { describe, expect, it } from 'vitest';
import {
  LAYOUT,
  canSplit,
  clampDockWidth,
  defaultDockWidth,
  dockTreeWidth,
  mainWidth,
  shouldAutoCollapseSidebar,
  shouldOverlayDockTree,
} from '../domain/layout';

/** Numbers come from main plan §3.2, not from what the implementation happens to do. */
describe('workspace layout math (§3.2)', () => {
  it('uses the specified minimums', () => {
    expect(LAYOUT.conversationMinPx).toBe(360);
    expect(LAYOUT.dockMinPx).toBe(520);
    expect(LAYOUT.dockTreeMinPx).toBe(180);
    expect(LAYOUT.dockTreeMaxPx).toBe(220);
    expect(LAYOUT.narrowBreakpointPx).toBe(1280);
  });

  it('refuses to split when the conversation would drop below its minimum', () => {
    expect(canSplit(879)).toBe(false);
    expect(canSplit(880)).toBe(true);
  });

  it('never lets the dock take the conversation minimum away', () => {
    expect(clampDockWidth(1600, 5000)).toBe(1600 - LAYOUT.conversationMinPx);
  });

  it('never squeezes the dock below its own minimum when a split is possible', () => {
    expect(clampDockWidth(1600, 10)).toBe(LAYOUT.dockMinPx);
  });

  it('defaults the expanded dock to roughly the main content remainder', () => {
    const width = defaultDockWidth(1600);
    expect(width).toBeGreaterThanOrEqual(LAYOUT.dockMinPx);
    expect(width).toBeLessThanOrEqual(1600 - LAYOUT.conversationMinPx);
    expect(width / 1600).toBeGreaterThan(0.4);
  });

  it('collapses the global sidebar below the narrow breakpoint', () => {
    expect(shouldAutoCollapseSidebar(1279)).toBe(true);
    expect(shouldAutoCollapseSidebar(1280)).toBe(false);
  });

  it('sizes the panes from what is left after the rail', () => {
    // At 1280 with the rail open, a dock of `1280 * ratio` plus a 240px rail and the
    // conversation minimum is wider than the window, and the two columns overlapped.
    expect(mainWidth(1280, false)).toBe(1280 - LAYOUT.sidebarExpandedPx - LAYOUT.gutterPx * 3)
    expect(mainWidth(1280, true)).toBe(1280 - LAYOUT.sidebarCollapsedPx - LAYOUT.gutterPx * 3)
    expect(canSplit(mainWidth(1280, false))).toBe(true)
    // A window too small for both minimums after the rail must not split.
    expect(canSplit(mainWidth(900, false))).toBe(false)
    expect(mainWidth(0, false)).toBe(0)
  });

  it('treats an unmeasured width as room to spare', () => {
    // The shell measures itself after mount, so 0 is "not yet", not "narrow". Reading
    // it as narrow collapsed the rail on every first paint and the author never saw
    // the task list at full width.
    expect(shouldAutoCollapseSidebar(0)).toBe(false);
    expect(shouldAutoCollapseSidebar(-1)).toBe(false);
  });

  it('keeps the internal file tree inside its band and inside the dock', () => {
    expect(dockTreeWidth(520)).toBeLessThanOrEqual(LAYOUT.dockTreeMaxPx);
    expect(dockTreeWidth(520)).toBeGreaterThanOrEqual(LAYOUT.dockTreeMinPx);
    // A dock narrower than the tree band must not be overdrawn by the tree.
    expect(dockTreeWidth(400)).toBeLessThanOrEqual(400);
  });
});

/**
 * 覆盖层还是并排，判的是**窗口**够不够，不是文稿栏自己多宽。
 *
 * 旧规则拿文稿栏宽度 `< 760` 当窄：1440 窗口下文稿栏默认 676px，于是每一台笔记本
 * 一开文稿就把文件树变成浮层，压住正文首行 269px（2026-11-22 实测）。而 1440 窗口
 * 明明放得下 220px 树 + 424px 正文。
 */
describe('文稿树覆盖层判据', () => {
  it('窗口放得下并排时，文稿栏再窄也不该变成覆盖层', () => {
    // 1440 窗口：文稿栏 676px（实测默认值），树 220px，正文仍有 424px。
    expect(shouldOverlayDockTree(1440, 676)).toBe(false);
    // 1600 窗口：文稿栏 768px。
    expect(shouldOverlayDockTree(1600, 768)).toBe(false);
    // 1920 窗口：文稿栏 952px。
    expect(shouldOverlayDockTree(1920, 952)).toBe(false);
  });

  it('窗口真的窄时才覆盖，且与文稿栏宽度无关', () => {
    expect(shouldOverlayDockTree(390, 390)).toBe(true);
    expect(shouldOverlayDockTree(749, 749)).toBe(true);
    expect(shouldOverlayDockTree(900, 900)).toBe(true);
    // 窗口窄但文稿栏被拖宽（单栏态）：仍然是覆盖层，因为窗口本身放不下两栏。
    expect(shouldOverlayDockTree(900, 880)).toBe(true);
  });

  it('窗口够宽但文稿栏被拖到放不下并排时，退回覆盖层', () => {
    // 1440 窗口，作者把文稿栏拖到 520px：220px 树 + 300px 正文，正文太窄。
    expect(shouldOverlayDockTree(1440, 520)).toBe(true);
  });

  it('宽度未知（首帧、隐藏、测量失败）时不覆盖', () => {
    expect(shouldOverlayDockTree(0, 0)).toBe(false);
    expect(shouldOverlayDockTree(1440, 0)).toBe(false);
  });
});
