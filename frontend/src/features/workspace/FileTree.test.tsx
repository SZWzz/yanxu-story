import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FileTree from "./FileTree";
import { buildFolderTree } from "@app/domain/folder-tree";
import { applyTranslations } from "@app/i18n";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = [
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "sidebar.new_note", "sidebar.rename_folder", "sidebar.delete_folder",
  "sidebar.folder_name", "sidebar.story_files", "sidebar.user_files", "folders.empty",
  "toolbar.delete_note", "folders.cannot_move_into_self", "move.failed_note",
  // 树的可访问名应当取 `sidebar.folders_and_notes`。**两个 key 都装成哨兵**是有意的：
  // 若实现仍写成 `sidebar.folder_name`，树名会是 `«sidebar.folder_name»`，
  // 与 `«sidebar.folders_and_notes»` 不相等 → 断言直接红（这就是它想抓的那个错）。
  "sidebar.folders_and_notes",
];

const notes = [
  { path: "第一卷/第一幕/开篇.md", name: "开篇", type: "note", folder: "第一卷/第一幕" },
  { path: "第一卷/第二幕.md", name: "第二幕", type: "note", folder: "第一卷" },
  { path: "人物.md", name: "人物", type: "note" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "第一卷/第一幕"];

// `renderTree()` 同时暴露 `container`（供 class/data-* 断言）与六个 handler（供调用断言）。
// 任务书原文的 `renderTree` 只 `return handlers`，而三条用例写的是
// `const { container } = renderTree()` —— 那会拿到 `undefined`，断言在读到 `.querySelector`
// 时抛错（不是断言失败）。这里把两者合成一个对象：既有形态与断言全部保留，只是让
// 它们真的能跑起来。
function renderTree() {
  const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
  const handlers = {
    onOpenNote: vi.fn(),
    onToggleFolder: vi.fn(),
    onRequestNewNote: vi.fn(),
    onRequestRenameFolder: vi.fn(),
    onRequestDeleteFolder: vi.fn(),
    onRequestDeleteNote: vi.fn(),
    // Task 6 新增：目录行上的投放出口（移动请求由面板转发给 `useMoveItem`）。
    onDropItem: vi.fn(),
  };
  const { container } = render(<FileTree tree={tree} handlers={handlers} />);
  return Object.assign({ container }, handlers);
}

describe("FileTree", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  it("树暴露 role=tree，行带 data-path/data-name/data-type", () => {
    const { container } = renderTree();
    const tree = container.querySelector("[role='tree']");
    expect(tree).toBeTruthy();
    const folder = container.querySelector(".folder-item[data-path='第一卷']");
    expect(folder?.getAttribute("data-name")).toBe("第一卷");
    const note = container.querySelector(".note-item[data-path='草稿.md']");
    expect(note?.getAttribute("data-type")).toBe("note");
  });

  it("树的可访问名来自 t('sidebar.folders_and_notes')（不是缺 key 的 folder_name）", () => {
    renderTree();
    // 用一个**具名的 key** 断言，而不是只断言「非空」：`sidebar.folder_name` 在两个词表里
    // 都不存在，`t()` 缺 key 时会返回 key 本身——那种写法在生产环境里把字符串
    // `sidebar.folder_name` 当成树的名字，而只断言「有名字」的测试永远抓不到它。
    expect(
      screen.getByRole("tree", { name: sentinel("sidebar.folders_and_notes") }),
    ).toBeTruthy();
  });

  it("文件夹按钮的可访问名是「展开文件夹 <名字>」，笔记按钮是笔记名", () => {
    renderTree();
    expect(screen.getByRole("button", { name: "展开文件夹 第一卷" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "草稿" })).toBeTruthy();
  });

  it("笔记行显式给出 aria-label（浏览器会把后代的删除按钮名算进行名，jsdom 不会）", () => {
    const { container } = renderTree();
    // 这条是**结构断言**，不是行为断言：真实浏览器推导行名时会把后代控件的 `aria-label`
    // 计入（行名会变成「草稿 删除文件：草稿」，与冻结写法
    // `getByRole("button", { name: "草稿" })` 撞成两条命中）；jsdom 侧的
    // `dom-accessibility-api` 在递归时跳过嵌套控件（`skipToStep2E = recursion && isControl`），
    // 所以这里只能钉住「属性存在且等于笔记名」。真实浏览器口径由 Task 10 的 oracle 用例覆盖。
    const note = container.querySelector(".note-item[data-path='草稿.md']");
    expect(note?.getAttribute("aria-label")).toBe("草稿");
  });

  it("参数化文案真的插值了 {{name}}（哨兵字典里没有占位符，测不到这一点）", () => {
    // 哨兵的值是 `«sidebar.new_note_in_folder»`，**不含** `{{name}}`——用哨兵断言时
    // 「实现把参数丢了」与「实现正确插值」都会通过。因此这一条换成词表里的**真实模板**
    // （`locales/zh-CN.json` 的 `sidebar.new_note_in_folder`），断言目录名出现在可访问名里。
    applyTranslations({
      locale: { sidebar: { new_note_in_folder: "在“{{name}}”中新建文档" } },
      fallback: {},
    });
    renderTree();
    const button = screen.getByRole("button", { name: "在“第一卷”中新建文档" });
    expect(button.getAttribute("aria-label")).toContain("第一卷");
  });

  it("折叠时子项不渲染；展开后出现（展开态来自 ui-store）", () => {
    renderTree();
    expect(screen.queryByText("第二幕")).toBeNull();
    useUiStore.setState({ expandedFolders: new Set(["第一卷", "第一卷/第一幕"]) });
    renderTree();
    expect(screen.getAllByText("第二幕").length).toBeGreaterThan(0);
  });

  it("点笔记调用 onOpenNote(path)，点文件夹切换展开", () => {
    const handlers = renderTree();
    fireEvent.click(screen.getByRole("button", { name: "草稿" }));
    expect(handlers.onOpenNote).toHaveBeenCalledWith("草稿.md");
    fireEvent.click(screen.getByRole("button", { name: "展开文件夹 第一卷" }));
    expect(handlers.onToggleFolder).toHaveBeenCalledWith("第一卷");
  });

  /**
   * **键盘冒泡（Task 5/8 评审的同一形态）**：行内的三个 hover 按钮是行的**后代**，
   * 行上的 `onKeyDown` 会收到它们的键盘事件——在删除/重命名按钮上按 Enter/Space 执行的是
   * 「展开文件夹 / 打开文档」（`preventDefault` 还会取消按钮自身的 Enter 激活）。
   * 鼠标路径靠 `stopRowClick` 守住，键盘路径原先一条断言都没有。
   *
   * jsdom 缺口照旧：它不实现「`<button>` 上 Enter 触发 click」，因此「删除回调被调用」那一半
   * 按浏览器的真实序列验（`keydown` 之后浏览器补一次 `click`）。
   */
  it("在文件夹行的删除按钮上按 Enter 不会展开该目录；浏览器的补击仍然删除", () => {
    const handlers = renderTree();
    const deleteButton = within(
      screen.getByRole("button", { name: "展开文件夹 第一卷" }),
    ).getByLabelText(sentinel("sidebar.delete_folder_for"));

    fireEvent.keyDown(deleteButton, { key: "Enter" });
    expect(handlers.onToggleFolder, "键盘路径不得执行「展开文件夹」").not.toHaveBeenCalled();

    fireEvent.click(deleteButton);
    expect(handlers.onRequestDeleteFolder).toHaveBeenCalledWith("第一卷", "第一卷");
    expect(handlers.onToggleFolder).not.toHaveBeenCalled();
  });

  it("在笔记行的删除按钮上按 Enter 不会打开该笔记", () => {
    const handlers = renderTree();
    const deleteButton = within(screen.getByRole("button", { name: "草稿" })).getByLabelText(
      sentinel("sidebar.delete_file_for"),
    );

    fireEvent.keyDown(deleteButton, { key: " " });
    expect(handlers.onOpenNote, "键盘路径不得打开文档").not.toHaveBeenCalled();

    fireEvent.click(deleteButton);
    expect(handlers.onRequestDeleteNote).toHaveBeenCalled();
    expect(handlers.onOpenNote).not.toHaveBeenCalled();
  });

  it("在行**本体**上按 Enter 仍然展开/打开（守卫不能把正常键盘激活一起挡掉）", () => {
    const handlers = renderTree();
    fireEvent.keyDown(screen.getByRole("button", { name: "展开文件夹 第一卷" }), { key: "Enter" });
    expect(handlers.onToggleFolder).toHaveBeenCalledWith("第一卷");
    fireEvent.keyDown(screen.getByRole("button", { name: "草稿" }), { key: "Enter" });
    expect(handlers.onOpenNote).toHaveBeenCalledWith("草稿.md");
  });

  it("根目录按故事资料/用户文件分组，分组属性是 data-story-files-group", () => {
    const { container } = renderTree();
    const system = container.querySelector("[data-story-files-group='system']");
    const user = container.querySelector("[data-story-files-group='user']");
    expect(system?.textContent).toContain("人物");
    expect(system?.textContent).not.toContain("草稿");
    expect(user?.querySelector(".note-item[data-path='草稿.md']")).toBeTruthy();
  });

  it("装饰性元素对辅助技术隐藏，hover 按钮的可访问名来自 t()", () => {
    const { container } = renderTree();
    // 文件夹行的展开箭头是装饰：aria-hidden="true"（test_story_ui.py:667 的同一条验收）
    expect(container.querySelector(".folder-item[data-path='第一卷'] span[aria-hidden='true']")).toBeTruthy();
    const deleteButton = container.querySelector(".note-item[data-path='草稿.md'] .note-delete-btn");
    expect(deleteButton?.getAttribute("aria-label")).toBe(sentinel("sidebar.delete_file_for"));
  });

  it("空目录显示「(空)」标记", () => {
    const tree = buildFolderTree([], ["空目录"], { sortMode: "a-z", hideUnderscoreFolders: false });
    render(<FileTree tree={tree} handlers={{} as never} />);
    // 顶层空目录在未折叠时不渲染内部标记，展开后才可见——因此先展开
    useUiStore.setState({ expandedFolders: new Set(["空目录"]) });
    render(<FileTree tree={tree} handlers={{} as never} />);
    expect(screen.getAllByText(new RegExp(sentinel("folders.empty"))).length).toBeGreaterThan(0);
  });
});
