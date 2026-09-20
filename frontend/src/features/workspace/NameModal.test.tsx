import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NameModal from "./NameModal";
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


/**
 * **真词条，逐字取自 `locales/zh-CN.json`**（`notes.already_exists`，原文含换行）。
 *
 * 为什么用真文案而不是转述：转述只验证「插值发生了」，真文案**同时**把「用户看到的这句话」
 * 钉住——而这两件事的失效方式不同（前者在组件漏传参数时红，后者在词条被改写时红）。
 *
 * 一处已知限制：单测跑在 `frontend/` 里，Vite 的模块解析**不允许**读到仓根的 `locales/`
 * （`import.meta.glob("../../../../locales/*.json")` 返回 0 项、直接 `?raw` 导入报
 * 「Failed to resolve import」），所以这份文案是**手抄同步**的。词条被改名/改占位符时
 * 测试仍然会红（渲染结果跟着词条变、这里的期望不变），但「词条本身没被改动」这件事
 * 只能靠评审看 diff。
 */
/** 真词条，逐字取自 `locales/zh-CN.json`（`validation.forbidden_chars`）。 */
const REAL_FORBIDDEN_CHARS = "名称包含禁止的字符：{{chars}}";

const REAL_ALREADY_EXISTS = '此位置已存在名为 "{{name}}" 的文档。\n请选择一个不同的名称。';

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
    render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(inOverlay("label[for='create-name-modal-input']")).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.create") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("common.cancel") })).toBeTruthy();
    expect(inOverlay("#create-name-modal-input")?.getAttribute("aria-label")).toBeTruthy();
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
    render(
      <NameModal kind="folder" targetFolder="第一卷" value="a:b" error="validation.forbidden_chars" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={onCancel} />,
    );
    const input = inOverlay("#create-name-modal-input")!;
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSubmit).toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(onCancel).toHaveBeenCalled();
    expect(inOverlay("[role='alert']")?.textContent).toBeTruthy();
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
   * **I1**：旧版把 Escape 绑在 `window` 上（`@keydown.escape.window`），因为浮层打开时焦点
   * 通常还在触发它的按钮上（浮层的**兄弟**）——处理函数挂在浮层自身时，真实浏览器里
   * Escape 完全不生效，而把 keyDown 派发在浮层节点上的测试永远看不见。
   */
  it("Escape 在事件目标位于浮层之外时也取消", () => {
    const onCancel = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={onCancel} />,
    );
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("Enter 在输入框里提交（旧版 Enter 绑在输入框上）", () => {
    const onSubmit = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    fireEvent.keyDown(inOverlay("#create-name-modal-input")!, { key: "Enter" });
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  /**
   * Enter 的**范围**是可配的（`enterFrom`）：旧版命名/模板框把 Enter 绑在名称输入框上
   * （`@keydown.enter`），只有确认框才是 window 级。焦点不在输入框里时按 Enter
   * 不该替用户提交——那一下应当是激活用户真正聚焦的那个控件。
   */
  it("焦点不在输入框里时 Enter 不提交（enterFrom: 'input'）", () => {
    const onSubmit = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(onSubmit).not.toHaveBeenCalled();
  });

  /**
   * 中文输入法：回车上屏那一下的 `keydown` 带 `isComposing`，此时提交会把**候选词**
   * 当成名字提交掉。这条是改进（旧版没有），不改变任何 oracle 可观察的请求序列。
   */
  /**
   * 合成期的 **Escape** 也不能关浮层：中文用户按 Escape 是想**收起候选词**，
   * 顺带把对话框关掉会连已经输入的内容一起丢。
   */
  it("输入法组合中的 Escape 不关闭浮层，组合结束后照常关闭", () => {
    const onCancel = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={onCancel} />,
    );
    fireEvent.keyDown(inOverlay("#create-name-modal-input")!, { key: "Escape", isComposing: true });
    expect(onCancel, "合成期按 Escape 是收候选词，不是关浮层").not.toHaveBeenCalled();
    fireEvent.keyDown(inOverlay("#create-name-modal-input")!, { key: "Escape", isComposing: false });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("输入法组合中的 Enter 不提交（isComposing）", () => {
    const onSubmit = vi.fn();
    render(
      <NameModal kind="note" targetFolder="" value="开" error="" busy={false} onSubmit={onSubmit} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    fireEvent.keyDown(inOverlay("#create-name-modal-input")!, { key: "Enter", isComposing: true });
    expect(onSubmit).not.toHaveBeenCalled();
    // 组合结束后同一位置的 Enter 照常提交。
    fireEvent.keyDown(inOverlay("#create-name-modal-input")!, { key: "Enter", isComposing: false });
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  /**
   * 补：错误槽的文案必须来自 `t()`，不是把 key 原样回显。
   *
   * 任务书的那条断言只要求 `[role='alert']` 的 textContent **truthy**——一个把 `error`
   * 当成已翻译文案直接渲染、或把 key 原样打印的实现都能满足它。哨兵字典下
   * `t(key)` 是 `«key»`，与 key 字面量不同，因此这里能分辨两种实现。
   */
  it("错误槽渲染的是 t(key) 的结果，不是 key 字面量", () => {
    render(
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
    const alert = inOverlay("[role='alert']");
    expect(alert?.textContent).toBe(sentinel("validation.forbidden_chars"));
    expect(alert?.textContent).not.toBe("validation.forbidden_chars");
  });

  /**
   * **`{{chars}}` 的插值必须有人验证**（与 `{{name}}` 同类，这条缺陷先于本轮存在）。
   *
   * 词表里 `validation.forbidden_chars` 是真占位符（`locales/zh-CN.json` =
   * `名称包含禁止的字符：{{chars}}`，en-US 同），而组件自己补 `chars` 参数
   * （`FORBIDDEN_CHARS_DISPLAY`）——**把它删掉，用户会看到 `{{chars}}`，而在此之前
   * 相关断言全是哨兵（哨兵值里没有占位符），单测全绿**，也没有浏览器用例碰这条 key。
   *
   * 因此这里用真词条做 override，断言**展开后的整句**（含真实字符表 `\ / : * ? " < > |`）。
   */
  it("禁用字符错误把 {{chars}} 展开成字符表（不是把 {{chars}} 原样渲染出来）", () => {
    installSentinelDictionary(KEYS, {
      "validation.forbidden_chars": REAL_FORBIDDEN_CHARS,
    });
    render(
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
    expect(inOverlay("[role='alert']")?.textContent).toBe(
      '名称包含禁止的字符：\\ / : * ? " < > |',
    );
  });

  /**
   * `errorParams` 必须真的插进文案里。哨兵字典里 `notes.already_exists` 没有占位符，
   * 因此**只断言哨兵是看不见这个缺陷的**——这里用一个带 `{{name}}` 的字典断言真实插值，
   * 并显式断言没有把 `{{name}}` 原样渲染出来。
   */
  it("错误文案按 errorParams 插值（不是把 {{name}} 原样渲染出来）", () => {
    installSentinelDictionary(KEYS, { "notes.already_exists": REAL_ALREADY_EXISTS });
    render(
      <NameModal
        kind="note"
        targetFolder="第一卷"
        value="开篇"
        error="notes.already_exists"
        errorParams={{ name: "第一卷/开篇.md" }}
        busy={false}
        onSubmit={vi.fn()}
        onChange={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    const alert = inOverlay("[role='alert']")!;
    expect(alert.textContent).toBe(
      '此位置已存在名为 "第一卷/开篇.md" 的文档。\n请选择一个不同的名称。',
    );
  });

  it("没有错误时不渲染错误槽（合法输入不该看起来像失败）", () => {
    render(
      <NameModal kind="note" targetFolder="" value="开篇" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(inOverlay("[role='alert']")).toBeNull();
  });

  /**
   * 补：kind 决定标题与提交按钮文案——这是旧版两个独立模态合并成一个组件后**唯一**
   * 能证明「合并没有把语义抹平」的地方。只断言「按钮存在」的实现（例如永远用
   * `common.create`）在上面两条用例里能通过，在这里会红。
   */
  it("四种 kind 的标题彼此不同（旧版是四个不同的模态标题）", () => {
    const titles: Record<string, string> = {};
    for (const kind of ["note", "folder", "chapter", "rename-folder"] as const) {
      const { unmount } = render(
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
      titles[kind] = inOverlay("h2")?.textContent ?? "";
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
    expect(document.body.textContent).toContain(sentinel("notes.prompt_name_in_folder"));
    withFolder.unmount();

    const atRoot = render(
      <NameModal kind="note" targetFolder="" value="" error="" busy={false} onSubmit={vi.fn()} onChange={vi.fn()} onCancel={vi.fn()} />,
    );
    expect(document.body.textContent).toContain(sentinel("notes.prompt_name_with_path"));
    expect(document.body.textContent).not.toContain(sentinel("notes.prompt_name_in_folder"));
  });
});
