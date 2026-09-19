import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FileTree from "./FileTree";
import { buildFolderTree } from "@app/domain/folder-tree";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = [
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "sidebar.new_note", "sidebar.rename_folder", "sidebar.delete_folder",
  "sidebar.folder_name", "sidebar.story_files", "sidebar.user_files", "folders.empty",
  "toolbar.delete_note", "folders.cannot_move_into_self", "move.failed_note",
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

  it("文件夹按钮的可访问名是「展开文件夹 <名字>」，笔记按钮是笔记名", () => {
    renderTree();
    expect(screen.getByRole("button", { name: "展开文件夹 第一卷" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "草稿" })).toBeTruthy();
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
