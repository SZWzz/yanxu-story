import { describe, expect, it } from 'vitest';
import {
  LAYOUT,
  canSplit,
  clampDockWidth,
  defaultDockWidth,
  dockTreeWidth,
  mainWidth,
  shouldAutoCollapseSidebar,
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
