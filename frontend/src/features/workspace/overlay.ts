import { useEffect, useRef } from "react";

/**
 * 浮层（下拉 / 模态 / 确认框）挂到 `document.body` 的原因 —— **一个 jsdom 永远看不见的
 * 布局事实**（评审 C2）：
 *
 * 浮层曾经渲染在 `#sidebar-file-panel` 内部，而侧栏容器带 `md:translate-x-0`
 * （Tailwind v4 生成的是 `translate` **属性**，不只是 `transform`）与 `overflow-hidden`，
 * 折叠时还带 `md:invisible`。于是：
 * - `translate` 让侧栏容器成为 `position: fixed` 子元素的**包含块**，`fixed inset-0`
 *   量到的是侧栏那一列（实测 256×900）而不是视口；
 * - `overflow-hidden` 把它裁掉；
 * - 折叠时 `invisible` 让整个浮层**看不见也点不动** —— 而「删除项目」的按钮在主内容区，
 *   于是那一次确认框又一次静默失效（与 Task 3 内联确认框那次是同一后果、不同机制）。
 *
 * 单测永远发现不了：jsdom 不做布局、不做媒体查询，`position: fixed` 在它眼里就是视口。
 * 因此这条只能靠「portal 到 body」这个结构性做法来保证，而不是靠样式微调。
 */
export function useOverlayKeyboard(handlers: { onEnter: () => void; onEscape: () => void }): void {
  // 用 ref 保存回调、只订阅一次：否则每次渲染都要重挂监听（订阅/摘除的时序本身会变成噪声）。
  const latest = useRef(handlers);
  latest.current = handlers;

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        latest.current.onEscape();
        return;
      }
      if (event.key !== "Enter") return;
      // 焦点停在本浮层自己的按钮上时**不抢**：那时用户是在激活那个按钮
      // （Enter 在「取消」上应当取消）。抢过来会出现「按 Enter 本意是取消、结果提交了」
      // 这种反向结果。旧版把 Enter 绑在输入框上、确认框绑在 window 上，这里用一条规则
      // 同时覆盖两者：输入框里的 Enter 提交，按钮上的 Enter 归按钮。
      const target = event.target as HTMLElement | null;
      if (target && target.tagName === "BUTTON") return;
      event.preventDefault();
      latest.current.onEnter();
    };
    // 挂在 `document` 而不是浮层本身：浮层打开时焦点通常还在**触发它的按钮**上
    // （浮层的兄弟节点），事件不会冒泡经过浮层，于是 Escape 不取消、Enter 不确认——
    // 而组件测试把 keyDown 直接派发在浮层节点上，永远看不见这个差别。
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);
}
