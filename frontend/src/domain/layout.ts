/**
 * Workspace layout numbers and pure sizing math.
 * Every constant traces to main plan §3.2; the shell reads no other source for
 * these, so a change to the spec shows up as one failing test here.
 */
export const LAYOUT = {
  sidebarExpandedPx: 240,
  sidebarCollapsedPx: 36,
  /** Primary global icon/label rail (Palette A dual-rail chat / single-rail pages). */
  navRailExpandedPx: 156,
  navRailCollapsedPx: 48,
  /** Second-column conversation panel shown only on the chat surface. */
  conversationPanelPx: 264,
  conversationMinPx: 360,
  dockMinPx: 520,
  dockTreeMinPx: 180,
  dockTreeMaxPx: 220,
  /** 草稿树占文稿栏的比例：Figma 017 在 676px 的栏里要的是 216px。 */
  dockTreeRatio: 0.32,
  /**
   * 窗口窄到这个值以下，文件树才浮在正文上（覆盖层）。
   * 1024 是"两栏真的放不下"的那一档：再宽就该并排，把宽度还给阅读。
   */
  dockTreeOverlayWindowPx: 1024,
  /** 并排时正文至少要有这么宽，否则树退回覆盖层。取对话栏同一档最小宽度。 */
  dockTreeSideBySideMinPx: 360,
  /** Expanded dock defaults to ~55-60% of the main content remainder. */
  dockDefaultRatio: 0.575,
  narrowBreakpointPx: 1280,
  resizeStepPx: 40,
  /** The shell's `gap-2`: one between the rail and the panes, one around the separator. */
  gutterPx: 8,
} as const;

/** A split needs room for both panes at their own minimums. */
export function canSplit(availablePx: number): boolean {
  return availablePx >= LAYOUT.conversationMinPx + LAYOUT.dockMinPx;
}

/**
 * What the conversation and the dock actually have: the shell minus the task rail and
 * the two gutters plus separator that sit between the panes. Measuring the split
 * against the whole window let a 1280 window open a 736px dock beside a 240px rail,
 * and the two overlapped.
 *
 * 第二个参数按字面读：栏此刻是不是收着的。抽屉态（`ProjectShell` 里浮在内容之上的那一层）
 * 要传 `true`，那 240px 不该从正文里扣。别把它改名成意思相反的 `railTakesRoom` ——
 * 原地翻转一个布尔参数的语义会让每个照旧传值的调用点悄悄反过来，两条 dock 宽度判据当场就是证据。
 */
export function mainWidth(availablePx: number, sidebarCollapsed: boolean): number {
  if (availablePx <= 0) return 0;
  const rail = sidebarCollapsed ? LAYOUT.sidebarCollapsedPx : LAYOUT.sidebarExpandedPx;
  return Math.max(0, availablePx - rail - LAYOUT.gutterPx * 3);
}

/**
 * Clamp a requested dock width.
 * When a split is impossible the dock takes everything (single-pane), rather
 * than letting the conversation shrink under its minimum.
 */
export function clampDockWidth(availablePx: number, requestedPx: number): number {
  if (!canSplit(availablePx)) return Math.max(0, availablePx);
  const max = availablePx - LAYOUT.conversationMinPx;
  const min = LAYOUT.dockMinPx;
  return Math.round(Math.min(Math.max(requestedPx, min), max));
}

export function defaultDockWidth(availablePx: number): number {
  return clampDockWidth(availablePx, Math.round(availablePx * LAYOUT.dockDefaultRatio));
}

export function conversationWidth(availablePx: number, dockWidthPx: number): number {
  return Math.max(0, availablePx - dockWidthPx);
}

/** Below the breakpoint the global rail folds instead of squeezing four columns. */
export function shouldAutoCollapseSidebar(availablePx: number): boolean {
  return availablePx > 0 && availablePx < LAYOUT.narrowBreakpointPx;
}

/** The tree lives inside the dock and must never exceed the dock itself. */
/**
 * 稿树那一栏的宽度（Figma 017）：跟着文稿栏的比例走，夹在 180–220 之间，也不超过栏宽。
 *
 * 这里原来是 `Math.max(LAYOUT.dockTreeMinPx, 0)` —— `0` 是个没填的占位符，式子恒等于 180，
 * 于是"按比例"从来没发生过：676px 的栏里树本该 216，实测只有 180，正文因此少了 36px。
 * 单测当时只断言"落在 [180,220] 内"，抓不到这件事（F04 §里记着这一条）。
 */
export function dockTreeWidth(dockWidthPx: number): number {
  if (dockWidthPx <= 0) return LAYOUT.dockTreeMinPx;
  const wanted = Math.round(dockWidthPx * LAYOUT.dockTreeRatio);
  return Math.max(
    LAYOUT.dockTreeMinPx,
    Math.min(LAYOUT.dockTreeMaxPx, wanted, Math.round(dockWidthPx)),
  );
}

/**
 * 文件树该不该浮在正文上（覆盖层），判的是**窗口**，不是文稿栏自己多宽。
 *
 * 旧规则拿文稿栏宽度 `< 760` 当窄：1440 窗口下文稿栏默认 676px，于是每一台笔记本
 * 一开文稿就把文件树变成浮层，压住正文首行 269px（2026-11-22 实测）。而 1440 窗口
 * 明明放得下 220px 树 + 424px 正文 —— 覆盖层本来只该是"窗口真的放不下两栏"时的退路。
 *
 * 两个条件都要满足才覆盖：
 *   1. 窗口窄到放不下并排（`windowPx < dockTreeOverlayWindowPx`）；
 *   2. 或者文稿栏被作者拖得太窄，树 + 正文最小宽度放不下。
 * 宽度未知（首帧、隐藏、测量失败）时**不覆盖**：宁可先并排，也不要闪一下浮层。
 */
export function shouldOverlayDockTree(windowPx: number, dockWidthPx: number): boolean {
  if (windowPx <= 0 || dockWidthPx <= 0) return false;
  if (windowPx < LAYOUT.dockTreeOverlayWindowPx) return true;
  // 并排时正文至少要有 `dockTreeSideBySideMinPx`；树取它自己的上限，避免"树变窄了正文还是不够"。
  return dockWidthPx - LAYOUT.dockTreeMaxPx < LAYOUT.dockTreeSideBySideMinPx;
}
