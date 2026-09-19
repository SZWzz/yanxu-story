import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";
import FilePanel from "./FilePanel";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = [
  "sidebar.files", "sidebar.new_button", "sidebar.loading_notes", "sidebar.no_notes_yet",
  "sidebar.create_first", "sidebar.drag_hint", "sidebar.root_folder", "sidebar.expand_all",
  "sidebar.collapse_all", "sidebar.story_files", "sidebar.user_files", "sidebar.folder_name",
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "toolbar.delete_note", "folders.empty",
  // 任务书的 KEYS 漏了这一条，而下面第三条断言要的是 `sentinel("sidebar.sort_a-z")`。
  // 哨兵字典里没有这个 key 时 `t()` 只会回退成字面 key，那条断言**恒不可满足**
  // （与实现无关）。补上它，断言才真的在验「可访问名来自 t()，不是硬编码中文」。
  "sidebar.sort_a-z",
];

function renderPanel(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

describe("FilePanel", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  it("面板与头部的 class/id 是既有断言依赖的形态", () => {
    const { container } = renderPanel(<FilePanel />);
    expect(container.querySelector("#sidebar-file-panel")?.className).toContain("sidebar-file-panel");
    expect(container.querySelector("#sidebar-files-header")?.className).toContain("sidebar-files-header");
    expect(container.querySelector("#sidebar-project-tree")?.className).toContain("sidebar-project-tree");
    expect(container.querySelector("#sidebar-project-root")?.className).toContain("sidebar-project-root");
    expect(container.querySelector("#sidebar-tree-toolbar")?.className).toContain("sidebar-tree-toolbar");
    // 恰好 1 个 actions 容器、恰好 3 个动作按钮
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-actions")).toHaveLength(1);
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-action")).toHaveLength(3);
    expect(container.querySelector("#sidebar-drag-zone")?.className).toContain("sidebar-drag-zone");
  });

  it("工具条的三个动作分别是排序、全展开、全折叠，可访问名来自 t()", () => {
    renderPanel(<FilePanel />);
    expect(screen.getByRole("button", { name: sentinel("sidebar.expand_all") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("sidebar.collapse_all") })).toBeTruthy();
    // 排序按钮的 title/aria-label 由 sortMode 决定：t('sidebar.sort_' + sortMode)
    expect(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") })).toBeTruthy();
  });

  it("点排序按钮循环到下一档并写 localStorage", () => {
    renderPanel(<FilePanel />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") }));
    expect(useUiStore.getState().sortMode).toBe("z-a");
    expect(localStorage.getItem("sortMode")).toBe("z-a");
  });

  it("拖拽根区在拖拽中显示「项目根目录」，否则显示提示文案", () => {
    const { container } = renderPanel(<FilePanel />);
    const zone = container.querySelector("#sidebar-drag-zone")!;
    expect(zone.textContent).toContain(sentinel("sidebar.drag_hint"));
    useUiStore.setState({ draggedItem: { path: "草稿.md", kind: "note" } });
    renderPanel(<FilePanel />);
    expect(container.querySelector("#sidebar-drag-zone")!.textContent).toContain(sentinel("sidebar.root_folder"));
  });
});
