import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FilePanel from "./FilePanel";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";
import { resetFolderTreeCacheForTests } from "./useFolderTree";

const KEYS = [
  "sidebar.files", "sidebar.new_button", "sidebar.loading_notes", "sidebar.no_notes_yet",
  "sidebar.create_first", "sidebar.drag_hint", "sidebar.root_folder", "sidebar.expand_all",
  "sidebar.collapse_all", "sidebar.story_files", "sidebar.user_files", "sidebar.folder_name",
  "sidebar.new_note_in_folder", "sidebar.rename_folder_for", "sidebar.delete_folder_for",
  "sidebar.delete_file_for", "toolbar.delete_note", "folders.empty",
  // 未就绪时那张状态卡的三条文案。
  "story.project_required", "story.project_entry_description", "story.create_open_project",
  // 任务书的 KEYS 漏了这一条，而下面第三条断言要的是 `sentinel("sidebar.sort_a-z")`。
  // 哨兵字典里没有这个 key 时 `t()` 只会回退成字面 key，那条断言**恒不可满足**
  // （与实现无关）。补上它，断言才真的在验「可访问名来自 t()，不是硬编码中文」。
  "sidebar.sort_a-z",
];

// service 层被替换成记录器：本文件要的是面板的 **DOM 契约**与「就绪 / 未就绪」两种形态，
// 不是 URL 拼装（那部分由 project-service.test.ts 逐字钉住）。
const service = vi.hoisted(() => ({ listProjects: vi.fn(), listNotes: vi.fn() }));
vi.mock("@app/services/project-service", () => ({ createProjectService: () => service }));
vi.mock("@app/services/document-service", () => ({ createDocumentService: () => ({}) }));

const READY_PROJECTS = { projects: [{ id: "p1", name: "甲项目" }], unclaimed_projects: [] };
const READY_NOTES = {
  project_id: "p1",
  project_root: { id: "p1", path: "" },
  notes: [{ path: "草稿.md", name: "草稿", type: "note" }],
  folders: ["第一卷"],
};

function renderPanel(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

/** 渲染一个**已就绪**的面板：目录查询带回一个项目、笔记查询带回一棵最小树。 */
async function renderReadyPanel() {
  service.listProjects.mockResolvedValue(READY_PROJECTS);
  service.listNotes.mockResolvedValue(READY_NOTES);
  localStorage.setItem("storyProjectId", "p1");
  const view = renderPanel(<FilePanel />);
  await screen.findByRole("button", { name: sentinel("sidebar.expand_all") });
  return view;
}

describe("FilePanel", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
    // `selectFolderTree` 是**模块级单条缓存**：不在每个用例前清掉，上一用例的树会串进下一用例。
    resetFolderTreeCacheForTests();
    // 缺省：目录查询永不落定 → 面板停在「未就绪」。用例自己按需改成已就绪。
    service.listProjects.mockReset().mockReturnValue(new Promise(() => {}));
    service.listNotes.mockReset();
  });

  it("未就绪：只渲染面板自己的状态卡，工具条/拖拽区/项目根/闸门一律不存在", () => {
    const { container } = renderPanel(<FilePanel />);

    // 面板外壳本身必须始终在（`next-shell.spec.mjs:102` 在**没有任何项目**时就断言它可见）。
    expect(container.querySelector("#sidebar-file-panel")?.className).toContain("sidebar-file-panel");
    expect(container.querySelector("#sidebar-files-header")?.className).toContain("sidebar-files-header");
    expect(container.querySelector("#sidebar-project-tree")?.className).toContain("sidebar-project-tree");
    expect(container.querySelector("[role='status']")?.textContent).toContain(sentinel("story.project_required"));

    // **断言缺席**。旧版把这一整块挂在 `x-show="storyProjectReady()"` + `x-show="projectRoot"` 之下
    // （BI-0778 / BI-0779）：未就绪时渲染它们，等于给一个不存在的项目提供展开/折叠/排序/拖拽，
    // 并把空的项目根标签露出来。
    expect(container.querySelector("#sidebar-tree-toolbar")).toBeNull();
    expect(container.querySelector("#sidebar-drag-zone")).toBeNull();
    expect(container.querySelector("#sidebar-project-root")).toBeNull();
    expect(container.querySelector("#project-root-label")).toBeNull();

    // 侧栏**不得**占用主内容区的闸门 id：同一 id 在 DOM 里出现两次时，严格模式定位器会直接抛错
    // （而不是给出可诊断的差异），`aria-live` 区也会变成两个。
    expect(container.querySelector("#story-project-gate")).toBeNull();
    expect(container.querySelector("#story-project-gate-select")).toBeNull();
  });

  it("未就绪卡片的创建入口通向项目创建表单（不是死按钮）", () => {
    const { container } = renderPanel(<FilePanel />);
    expect(screen.getByRole("button", { name: sentinel("story.create_open_project") })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: sentinel("story.create_open_project") }));
    expect(container.querySelector("#story-project-setup-id")).toBeTruthy();
    // 创建表单接管后，状态卡与项目根块都不再渲染（面板里只有一个渲染 owner）
    expect(container.querySelector("#sidebar-project-root")).toBeNull();
    expect(container.querySelector("[role='status']")).toBeNull();
  });

  it("已就绪：面板与头部的 class/id 是既有断言依赖的形态", async () => {
    const { container } = await renderReadyPanel();
    expect(container.querySelector("#sidebar-project-root")?.className).toContain("sidebar-project-root");
    expect(container.querySelector("#sidebar-tree-toolbar")?.className).toContain("sidebar-tree-toolbar");
    // 恰好 1 个 actions 容器、恰好 3 个动作按钮
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-actions")).toHaveLength(1);
    expect(container.querySelectorAll("#sidebar-tree-toolbar .sidebar-tree-toolbar-action")).toHaveLength(3);
    expect(container.querySelector("#sidebar-drag-zone")?.className).toContain("sidebar-drag-zone");
    // 项目根标签的三级回退：就绪时取第 1 级（项目名）
    expect(container.querySelector("#project-root-label")?.textContent).toBe("甲项目");
    // 就绪后不再渲染闸门（它是未就绪态的专属形态）
    expect(container.querySelector("#story-project-gate")).toBeNull();
  });

  it("工具条的三个动作分别是排序、全展开、全折叠，可访问名来自 t()", async () => {
    await renderReadyPanel();
    expect(screen.getByRole("button", { name: sentinel("sidebar.expand_all") })).toBeTruthy();
    expect(screen.getByRole("button", { name: sentinel("sidebar.collapse_all") })).toBeTruthy();
    // 排序按钮的 title/aria-label 由 sortMode 决定：t('sidebar.sort_' + sortMode)
    expect(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") })).toBeTruthy();
  });

  it("点排序按钮循环到下一档并写 localStorage", async () => {
    await renderReadyPanel();
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.sort_a-z") }));
    expect(useUiStore.getState().sortMode).toBe("z-a");
    expect(localStorage.getItem("sortMode")).toBe("z-a");
  });

  it("拖拽根区在拖拽中显示「项目根目录」，否则显示提示文案", async () => {
    const { container } = await renderReadyPanel();
    expect(container.querySelector("#sidebar-drag-zone")!.textContent).toContain(sentinel("sidebar.drag_hint"));
    // 拖拽态在 store 里，订阅者按引用收到通知 → 同一个渲染根直接重渲染（不需要再 render 一次）。
    act(() => {
      useUiStore.setState({ draggedItem: { path: "草稿.md", kind: "note" } });
    });
    await waitFor(() =>
      expect(container.querySelector("#sidebar-drag-zone")!.textContent).toContain(sentinel("sidebar.root_folder")),
    );
  });
});
