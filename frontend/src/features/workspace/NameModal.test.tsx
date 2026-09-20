import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NameModal from "./NameModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "sidebar.new_note", "sidebar.new_folder", "common.create", "common.cancel",
  "notes.input_placeholder", "folders.input_placeholder", "story.chapter_title",
  "notes.prompt_name", "folders.prompt_name", "notes.prompt_name_in_folder",
  "folders.prompt_name_with_path", "folders.rename_modal_title", "folders.rename_modal_description",
  "folders.rename_modal_label", "common.rename", "validation.forbidden_chars",
  "notes.empty_name", "folders.invalid_name", "validation.reserved_name",
  "story.new_chapter", "story.new_chapter_help", "notes.prompt_name_with_path",
  "folders.prompt_name_in_folder",
];

describe("NameModal", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("标题/标签/按钮文案按 kind 取不同 key，输入框有 label 关联", () => {
    const { container } = render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(container.querySelector("label[for='create-name-modal-input']")).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.create") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.cancel") })).toBeTruthy();
    expect(container.querySelector("#create-name-modal-input")?.getAttribute("aria-label")).toBeTruthy();
  });

  it("重命名文件夹用另一组 key", () => {
    render(
      <NameModal kind="rename-folder" targetFolder="" value="旧名" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(screen.getByText(sentinel("folders.rename_modal_description"))).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.rename") })).toBeTruthy();
  });

  it("Enter 提交、Escape 取消、有错误时渲染 role=alert", () => {
    const onSubmit = vi.fn();
    const onCancel = vi.fn();
    const { container } = render(
      <NameModal kind="folder" targetFolder="第一卷" value="a:b" error="validation.forbidden_chars" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={onCancel} />,
    );
    const input = container.querySelector("#create-name-modal-input")!;
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSubmit).toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(onCancel).toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  it("忙碌时禁止重复提交", () => {
    const onSubmit = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy onSubmit={onSubmit} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));
    expect(onSubmit).not.toHaveBeenCalled();
  });

  /**
   * 补：错误槽的文案必须来自 `t()`，不是把 key 原样回显。
   *
   * 任务书的那条断言只要求 `[role='alert']` 的 textContent **truthy**——一个把 `error`
   * 当成已翻译文案直接渲染、或把 key 原样打印的实现都能满足它。哨兵字典下
   * `t(key)` 是 `«key»`，与 key 字面量不同，因此这里能分辨两种实现。
   */
  it("错误槽渲染的是 t(key) 的结果，不是 key 字面量", () => {
    const { container } = render(
      <NameModal
        kind="note"
        targetFolder=""
        value="a:b"
        error="validation.forbidden_chars"
        busy={false}
        onSubmit={vi.fn()}
        onChange={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    const alert = container.querySelector("[role='alert']");
    expect(alert?.textContent).toBe(sentinel("validation.forbidden_chars"));
    expect(alert?.textContent).not.toBe("validation.forbidden_chars");
  });

  it("没有错误时不渲染错误槽（合法输入不该看起来像失败）", () => {
    const { container } = render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(container.querySelector("[role='alert']")).toBeNull();
  });

  /**
   * 补：kind 决定标题与提交按钮文案——这是旧版两个独立模态合并成一个组件后**唯一**
   * 能证明「合并没有把语义抹平」的地方。只断言「按钮存在」的实现（例如永远用
   * `common.create`）在上面两条用例里能通过，在这里会红。
   */
  it("四种 kind 的标题彼此不同（旧版是四个不同的模态标题）", () => {
    const titles: Record<string, string> = {};
    for (const kind of ["note", "folder", "chapter", "rename-folder"] as const) {
      const { container, unmount } = render(
        <NameModal
          kind={kind}
          targetFolder="第一卷"
          value=""
          error=""
          busy={false}
          onSubmit={vi.fn()}
          onChange={vi.fn()}
          onCancel={vi.fn()}
        />,
      );
      titles[kind] = container.querySelector("h2")?.textContent ?? "";
      unmount();
    }
    expect(titles.note).toBe(sentinel("sidebar.new_note"));
    expect(titles.folder).toBe(sentinel("sidebar.new_folder"));
    expect(titles.chapter).toBe(sentinel("story.new_chapter"));
    expect(titles["rename-folder"]).toBe(sentinel("folders.rename_modal_title"));
    expect(new Set(Object.values(titles)).size).toBe(4);
  });

  /**
   * 补：上下文目录会出现在提示文案里（旧版 `createNameModalHelpText`）。
   * `targetFolder` 为空时走「可用斜杠建多级」的另一条 key——两条 key 不同，
   * 因此一个「永远渲染同一条提示」的实现会在这里红。
   */
  it("有上下文目录与没有上下文目录走两条不同的提示 key", () => {
    const withFolder = render(
      <NameModal kind="note" targetFolder="第一卷" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(withFolder.container.textContent).toContain(sentinel("notes.prompt_name_in_folder"));
    withFolder.unmount();

    const atRoot = render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(atRoot.container.textContent).toContain(sentinel("notes.prompt_name_with_path"));
    expect(atRoot.container.textContent).not.toContain(sentinel("notes.prompt_name_in_folder"));
  });
});
