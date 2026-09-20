import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ConfirmModal from "./ConfirmModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

/**
 * 浮层根节点。**必须是 `document.body` 的直接子节点**——这是评审 C2 的结构要求，不是查询技巧：
 * 浮层渲染在 `#sidebar-file-panel` 内部时，侧栏的 `translate` 属性会把它变成 `fixed` 的包含块
 * （`fixed inset-0` 量到的是侧栏那一列），`overflow-hidden` 会裁掉它，折叠时 `md:invisible`
 * 还会让整个浮层看不见也点不动。jsdom 不做布局，所以只能靠这条**结构断言**守住。
 */
function overlayRoot(which: "dropdown" | "template" | "name" | "confirm"): HTMLElement {
  const element = document.querySelector(`[data-overlay='${which}']`);
  expect(element, `浮层 ${which} 不存在`).toBeTruthy();
  expect(
    (element as HTMLElement).parentElement,
    `浮层 ${which} 必须 portal 到 document.body（评审 C2）`,
  ).toBe(document.body);
  return element as HTMLElement;
}

/** 浮层内部的查询：浮层与它的内容都在 `document.body` 上，不在 RTL 的 `container` 里。 */
const inOverlay = (selector: string) => document.body.querySelector(selector);
const allInOverlay = (selector: string) => document.body.querySelectorAll(selector);


describe("ConfirmModal", () => {
  beforeEach(() => installSentinelDictionary(["common.confirm_title"]));

  it("是 role=alertdialog，且三个 id 关系齐全（旧版 index.html:10499-10503）", () => {
    render(
      <ConfirmModal
        message="删除 草稿？"
        confirmLabel="删除"
        cancelLabel="取消"
        danger
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.getAttribute("aria-labelledby")).toBe("confirm-modal-title");
    expect(dialog.getAttribute("aria-describedby")).toBe("confirm-modal-desc");
    // 两个 id 必须真的有对应的元素，否则 aria-labelledby 指向空气（读屏只读出「对话框」）。
    expect(inOverlay("#confirm-modal-title")?.textContent).toBe(
      sentinel("common.confirm_title"),
    );
    expect(inOverlay("#confirm-modal-desc")?.textContent).toBe("删除 草稿？");
  });

  it("z-index 是 1250：高于下拉（1000）与其它模态（1100/1200）", () => {
    render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(Number(overlayRoot("confirm").style.zIndex)).toBe(1250);
  });

  it("确认/取消各自回调；点遮罩本体取消、点面板内部不取消", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={onConfirm} onCancel={onCancel} />,
    );
    const overlayElement = overlayRoot("confirm");
    const dialog = screen.getByRole("alertdialog");
    fireEvent.click(dialog);
    expect(onCancel, "点面板内部不该取消").not.toHaveBeenCalled();
    fireEvent.click(overlayElement);
    expect(onCancel).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    expect(onCancel).toHaveBeenCalledTimes(2);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  /**
   * **I1 的可执行判据**：旧版把这两个键绑在 `window` 上（`index.html:10491-10541`），
   * 因为浮层打开时焦点通常还在**触发它的按钮**上（浮层的兄弟节点），事件不会冒泡经过浮层。
   * 处理函数挂在浮层自身时，真实浏览器里的 Escape **完全不生效**——而组件测试把 keyDown
   * 直接派发在浮层节点上，永远看不见这个差别。这里把事件派发在浮层**之外**（`document.body`）。
   */
  it("Escape / Enter 在事件目标位于浮层之外时也生效（键盘挂在 document 上）", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={onConfirm} onCancel={onCancel} />,
    );
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  /**
   * Enter 落在浮层自己的按钮上时**不抢**：那时用户是在激活那个按钮
   * （按 Enter 本意是「取消」，被抢成「确认」是反向结果）。
   */
  it("焦点在浮层按钮上时 Enter 归按钮，不被劫持成确认", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={onConfirm} onCancel={onCancel} />,
    );
    fireEvent.keyDown(screen.getByRole("button", { name: "取消" }), { key: "Enter" });
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("标题按旧版透传：给了 title 用它，空串才回落 common.confirm_title", () => {
    const withTitle = render(
      <ConfirmModal title="«story.delete_project_title»" message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(inOverlay("#confirm-modal-title")?.textContent).toBe("«story.delete_project_title»");
    withTitle.unmount();

    const withoutTitle = render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(inOverlay("#confirm-modal-title")?.textContent).toBe(sentinel("common.confirm_title"));
  });

  it("Escape 取消、Enter 确认（旧版的 window 级快捷键）", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={onConfirm} onCancel={onCancel} />,
    );
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Enter" });
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  /**
   * 危险动作的确认按钮用 `--error` 底色（旧版 `:style="confirmModalDanger ? 'background-color: var(--error)'"`）。
   * 这条断言必须**读到内联样式**：非危险时是 `--accent-primary`，两者在类名上无法区分。
   */
  it("危险动作的确认按钮用 --error 底色，非危险用 --accent", () => {
    const danger = render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    // 按**可访问名**取（DOM 里取消在前、确认在后，与旧版一致），不靠 `querySelector("button")` 的顺序。
    expect(screen.getByRole("button", { name: "删除" }).style.backgroundColor).toBe("var(--error)");
    danger.unmount();

    const safe = render(
      <ConfirmModal message="m" confirmLabel="确定" cancelLabel="取消" danger={false} onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "确定" }).style.backgroundColor).toBe("var(--accent-primary)");
  });

  it("确认/取消的文案逐字来自 props（调用方已翻译），不是组件自己挑的 key", () => {
    render(
      <ConfirmModal message="m" confirmLabel="删除项目" cancelLabel="算了" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "删除项目" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "算了" })).toBeTruthy();
  });
});
