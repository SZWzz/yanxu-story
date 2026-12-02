/**
 * 把 Tab 焦点圈在一个容器里（覆盖层、对话框）。
 *
 * 为什么需要它：`role="dialog"` + `aria-modal="true"` 只是**声明**，浏览器不会因此
 * 拦住 Tab。2026-11-22 实测：文稿树覆盖层打开时，第 17 个 Tab 就落到了背后的 `BODY`，
 * 作者会一边看着浮层一边把焦点丢到看不见的地方。
 *
 * 这里只做一件事：在容器内首尾之间回绕。不抢初始焦点（调用方自己决定落在哪），
 * 不处理 Escape（那是调用方的语义），也不监听容器外的元素。
 */

const FOCUSABLE = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'summary',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

/** 容器里此刻真的能被 Tab 接到的元素，按文档顺序。 */
export function focusableWithin(container: HTMLElement): HTMLElement[] {
  return [...container.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((element) => {
    if (element.hasAttribute('disabled') || element.getAttribute('aria-hidden') === 'true') return false;
    // `display:none` 的子树在 jsdom 里量不到尺寸，所以先看最近的 hidden 祖先。
    if (element.closest('[hidden], [inert]')) return false;
    return true;
  });
}

/**
 * 处理一次 Tab 按键。返回 `true` 表示已经处理（调用方应 `preventDefault`）。
 *
 * 边界条件按"焦点此刻在哪"分三种：
 *   - 在容器外（或容器本身）：Shift+Tab 去最后一个，Tab 去第一个；
 *   - 在最后一个上按 Tab：回到第一个；
 *   - 在第一个上按 Shift+Tab：去最后一个。
 */
export function handleFocusTrapKey(
  event: Pick<KeyboardEvent, 'key' | 'shiftKey'>,
  container: HTMLElement | null,
  active: Element | null = typeof document === 'undefined' ? null : document.activeElement,
): boolean {
  if (event.key !== 'Tab' || !container) return false;
  const focusable = focusableWithin(container);
  if (focusable.length === 0) return false;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const inside = active instanceof Node && container.contains(active);

  if (!inside) {
    (event.shiftKey ? last : first).focus();
    return true;
  }
  if (event.shiftKey && active === first) {
    last.focus();
    return true;
  }
  if (!event.shiftKey && active === last) {
    first.focus();
    return true;
  }
  return false;
}
