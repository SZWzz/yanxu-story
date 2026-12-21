/**
 * 输入区工具控件的共同尺寸（2026-12-14）。
 *
 * 「授权」「参考」「作者」三颗并排，之前分别是 17/16px 图标、13/13/11px 文字、
 * 27/28/32px 高度和 6/6/4px 内边距：读者一眼就能看出没对齐。这里把高度、字号、
 * 图标、内边距、圆角与状态色收成一份，三个组件都从这里取。
 */
export const COMPOSER_TOOL_CONTROL =
  'inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-line-soft bg-inset/60 px-2.5 text-ui text-ink-2 transition-colors hover:border-line hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:pointer-events-none disabled:opacity-50';

/** 图标与文字同档：16px 图标对 13px 文字，不再混 17px。 */
export const COMPOSER_TOOL_ICON = 'size-4 shrink-0';
