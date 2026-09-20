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
/** Enter 的生效范围。`document` = 浮层打开期间任意位置（旧版确认框的 `@keydown.enter.window`）； */
/** `input` = 只有焦点在输入框里（旧版把命名框与模板框的 Enter 绑在名称输入框上）。 */
export type EnterScope = "document" | "input";

export function useOverlayKeyboard(
  handlers: { onEnter: () => void; onEscape: () => void },
  options: { enterFrom?: EnterScope } = {},
): void {
  const { enterFrom = "document" } = options;
  // 用 ref 保存回调、只订阅一次：否则每次渲染都要重挂监听（订阅/摘除的时序本身会变成噪声）。
  // **赋值在 `useEffect` 里**而不是渲染期：渲染期写 ref 是 React 明确不建议的形态
  // （并发渲染下被丢弃的那一次渲染会覆盖掉正在挂载的那一份）。
  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });
  const scope = useRef(enterFrom);
  useEffect(() => {
    scope.current = enterFrom;
  });

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      // 中文输入法：合成期的按键属于**候选词**，不是浮层的动作。
      // - Enter：回车上屏那一下带 `isComposing`，此时提交会把候选词当内容提交掉；
      // - Escape：合成期用户按 Escape 是想**收起候选词**，不该顺带把整个浮层关掉
      //   （关掉会连已输入的内容一起丢）。
      // 两条都是**改进**（旧版没有），不会改变任何 oracle 可观察的请求序列。
      if (event.isComposing) return;
      if (event.key === "Escape") {
        latest.current.onEscape();
        return;
      }
      if (event.key !== "Enter") return;

      const target = event.target as HTMLElement | null;
      if (scope.current === "input") {
        // 旧版命名/模板框的 Enter 只绑在名称输入框上：焦点不在输入框里时不提交，
        // 让那个控件自己处理 Enter（用户是按在按钮上就激活按钮）。
        const tag = target?.tagName;
        if (tag !== "INPUT" && tag !== "TEXTAREA") return;
      } else if (target && target.tagName === "BUTTON") {
        // 确认框是 window 级 Enter；但焦点停在本浮层自己的按钮上时**不抢**——那时用户是在
        // 激活那个按钮（Enter 在「取消」上应当取消）。抢过来会出现「按 Enter 本意是取消、
        // 结果确认了」这种反向结果。
        return;
      }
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
