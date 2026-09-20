import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ConfirmModal from "./ConfirmModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

describe("ConfirmModal", () => {
  beforeEach(() => installSentinelDictionary(["common.confirm_title"]));

  it("是 role=alertdialog，且三个 id 关系齐全（旧版 index.html:10499-10503）", () => {
    const { container } = render(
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
    expect(container.querySelector("#confirm-modal-title")?.textContent).toBe(
      sentinel("common.confirm_title"),
    );
    expect(container.querySelector("#confirm-modal-desc")?.textContent).toBe("删除 草稿？");
  });

  it("z-index 是 1250：高于下拉（1000）与其它模态（1100/1200）", () => {
    const { container } = render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(Number((container.firstElementChild as HTMLElement).style.zIndex)).toBe(1250);
  });

  it("确认/取消各自回调；点遮罩本体取消、点面板内部不取消", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const { container } = render(
      <ConfirmModal message="m" confirmLabel="删除" cancelLabel="取消" danger onConfirm={onConfirm} onCancel={onCancel} />,
    );
    const overlay = container.firstElementChild as HTMLElement;
    const dialog = screen.getByRole("alertdialog");
    fireEvent.click(dialog);
    expect(onCancel, "点面板内部不该取消").not.toHaveBeenCalled();
    fireEvent.click(overlay);
    expect(onCancel).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    expect(onCancel).toHaveBeenCalledTimes(2);
    expect(onConfirm).toHaveBeenCalledTimes(1);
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
