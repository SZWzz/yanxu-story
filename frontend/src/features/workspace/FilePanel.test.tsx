import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FilePanel from "./FilePanel";
import WorkspaceMain from "./WorkspaceMain";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useDocumentSessionStore } from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { resetFolderTreeCacheForTests } from "./useFolderTree";

/**
 * 浮层（下拉/命名/模板/确认）**portal 到 `document.body`**（评审 C2）：侧栏容器带 `translate`
 * 属性（Tailwind v4）+ `overflow-hidden`，折叠时还有 `md:invisible`——浮层留在侧栏内部时
 * `fixed inset-0` 量到的是侧栏那一列，折叠后更是看不见也点不动。因此它们的查询根是
 * `document.body`，不是 RTL 的 `container`。
 */
const inOverlay = (selector: string) => document.body.querySelector(selector);

/** 浮层根节点：必须**直接**挂在 `document.body` 上（C2 的结构判据，jsdom 唯一能验的部分）。 */
function overlayRoot(which: "dropdown" | "template" | "name" | "confirm"): HTMLElement {
  const element = document.querySelector(`[data-overlay='${which}']`);
  expect(element, `浮层 ${which} 不存在`).toBeTruthy();
  expect(
    (element as HTMLElement).parentElement,
    `浮层 ${which} 必须 portal 到 document.body`,
  ).toBe(document.body);
  return element as HTMLElement;
}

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
const REAL_ALREADY_EXISTS = '此位置已存在名为 "{{name}}" 的文档。\n请选择一个不同的名称。';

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
  // Task 6 的 CRUD 表面用到的文案。
  "folders.confirm_delete", "notes.confirm_delete", "media.confirm_delete", "common.delete",
  "common.cancel", "common.create", "common.rename", "folders.rename_modal_title",
  "folders.rename_modal_description", "folders.rename_modal_label", "notes.prompt_name",
  "notes.prompt_name_in_folder", "folders.prompt_name_in_folder", "sidebar.new_note",
  "folders.prompt_name_with_path", "notes.prompt_name_with_path",
  "sidebar.new_folder", "folders.already_exists", "notes.already_exists",
  "templates.create_from_template", "templates.select_template", "templates.choose_template",
  "templates.available_placeholders", "templates.no_templates", "templates.create_note",
  "story.new_chapter", "story.new_project", "story.new_story_items", "story.new_document_items",
  "sidebar.new_drawing", "sidebar.new_from_template", "folders.input_placeholder",
  "notes.input_placeholder", "sidebar.prompt_name", "story.project_root",
  "story.project_entry_heading", "story.open_project", "story.choose_project",
  "story.delete_project", "story.delete_project_confirm", "story.delete_project_confirm_button",
  "story.delete_project_title",
  "story.project_name", "story.project_description", "story.save_project", "common.confirm_title",
];

// service 层被替换成记录器：本文件要的是面板的 **DOM 契约**、CRUD 的派发与「就绪 / 未就绪」
// 两种形态，不是 URL 拼装（那部分由 project-service.test.ts 与 mutations.test.tsx 钉住）。
const service = vi.hoisted(() => ({
  listProjects: vi.fn(),
  listNotes: vi.fn(),
  createFolder: vi.fn(),
  renameFolder: vi.fn(),
  deleteFolder: vi.fn(),
  moveNote: vi.fn(),
  moveMedia: vi.fn(),
  moveFolder: vi.fn(),
  listTemplates: vi.fn(),
  createNoteFromTemplate: vi.fn(),
  deleteProject: vi.fn(),
}));
const documents = vi.hoisted(() => ({
  create: vi.fn(),
  read: vi.fn(),
  save: vi.fn(),
  remove: vi.fn(),
}));
vi.mock("@app/services/project-service", () => ({ createProjectService: () => service }));
vi.mock("@app/services/document-service", () => ({ createDocumentService: () => documents }));

const READY_PROJECTS = { projects: [{ id: "p1", name: "甲项目" }], unclaimed_projects: [] };
const READY_NOTES = {
  project_id: "p1",
  project_root: { id: "p1", path: "" },
  notes: [
    { path: "草稿.md", name: "草稿", type: "note" },
    // 嵌套目录里再放一篇：拖拽「移动」必须真的改路径（移到原目录是旧版的 no-op 短路，
    // 只用根目录那篇是测不出请求是否发出的）。
    { path: "第一卷/第一幕.md", name: "第一幕", type: "note", folder: "第一卷" },
  ],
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
    // 本文件消费 `useDocumentSessionStore`（面板的打开文档出口与重命名改键都走它），
    // 而它是**模块级单例**：不重置，上一条用例留下的活动条目/挂起保存会渗进下一条
    // （`AppShell.test.tsx`、`DocumentSurface.test.tsx` 都在 beforeEach 里重置它）。
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
    // `selectFolderTree` 是**模块级单条缓存**：不在每个用例前清掉，上一用例的树会串进下一用例。
    resetFolderTreeCacheForTests();
    // 缺省：目录查询永不落定 → 面板停在「未就绪」。用例自己按需改成已就绪。
    service.listProjects.mockReset().mockReturnValue(new Promise(() => {}));
    service.listNotes.mockReset();
    for (const method of ["createFolder", "renameFolder", "deleteFolder", "moveNote", "moveMedia", "moveFolder", "listTemplates", "createNoteFromTemplate"] as const) {
      service[method].mockReset().mockResolvedValue({});
    }
    for (const method of ["create", "read", "save", "remove"] as const) {
      documents[method].mockReset().mockResolvedValue({});
    }
    service.listTemplates.mockResolvedValue({ templates: [] });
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

  /**
   * Task 6 收掉的实测缺陷：创建入口**不再自己渲染表单**。
   *
   * 面板的未就绪卡片与主内容区的闸门曾经各自渲染一份 `ProjectCreator`，两处都打开时
   * DOM 里有 2 个 `#story-project-setup-id`。旧版只有一个创建面
   * （`openStoryProjectCreator()`，`app.js:2784-2797`）。现在两个入口都只调用
   * `openProjectCreator()`，表单由 `WorkspaceMain` 渲染一份。
   *
   * 面板单独渲染时**不该**出现表单——这正是「面板不再是渲染 owner」的可执行判据。
   */
  /**
   * **就绪守卫（评审 I4 的同类分歧）**：旧版每个创建路径的第一句都是
   * `requireProjectForDocumentAction(...)`——未就绪时它打开**项目创建器**、返回 false，
   * 命名模态根本不出现，因此这条路径上**一条请求都不发**。
   * 少了守卫，无项目时点「新建文档」会开出一个可提交的命名模态 → 旧版不存在的
   * `POST /api/notes/...`（oracle 有这条用例）。
   *
   * 下拉**本身**照常打开（旧版 `toggleNewDropdown` 不查就绪），被挡的是**动作**。
   */
  /**
   * **Bundle B**：下拉的定位锚点原先存在 `FilePanel` 的本地 state 里，而首页统计条的
   * 「新建」也开**同一个**下拉 → 从首页打开时没有锚点，落在 `{0, 0}`（覆盖层左上角）。
   * 现在锚点由打开方写进 store（`newItemAnchor`），两条路径都带锚点。
   *
   * **为什么必须把矩形桩掉**：jsdom 不做布局，`getBoundingClientRect()` 恒为全 0——
   * 不桩的话「从首页打开」与「有锚点」在断言里长得一样，这条用例就退化成恒真。
   * 桩按元素所在区域给**两个不同**的矩形，因此「用了谁的锚点」是可分辨的。
   */
  it("首页统计条打开下拉：按统计条按钮的锚点定位（不是 {0,0}）", async () => {
    const sidebarRect = { top: 40, bottom: 68, left: 12, right: 140 };
    const statsRect = { top: 300, bottom: 336, left: 640, right: 760 };
    const asDomRect = (rect: { top: number; bottom: number; left: number; right: number }) => ({
      ...rect,
      x: rect.left,
      y: rect.top,
      width: rect.right - rect.left,
      height: rect.bottom - rect.top,
      toJSON: () => rect,
    }) as DOMRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return asDomRect(this.closest("#sidebar-file-panel") ? sidebarRect : statsRect);
    });

    // 这个 describe 的缺省是「目录查询永不落定」（面板停在未就绪），这条用例要的是
    // **已就绪 + 当前目录有内容**（统计条只在有内容时渲染），因此自己把夹具备好。
    service.listProjects.mockReset().mockResolvedValue(READY_PROJECTS);
    service.listNotes.mockReset().mockResolvedValue(READY_NOTES);
    localStorage.setItem("storyProjectId", "p1");

    const { container } = renderPanel(<><FilePanel /><WorkspaceMain /></>);
    await screen.findByRole("button", { name: sentinel("sidebar.expand_all") });
    // 统计条只在当前目录有内容时渲染（根层那篇「草稿.md」）。
    const statsBarButton = await waitFor(() => {
      const button = within(container.querySelector("#main-content-area") as HTMLElement).getByRole(
        "button",
        { name: sentinel("sidebar.new_button") },
      );
      expect(button).toBeTruthy();
      return button;
    });

    fireEvent.click(statsBarButton);
    const menu = overlayRoot("dropdown");
    // 旧版口径：锚点下方 4px、左对齐（`app.js:11012-11013`），视口足够大时不翻。
    expect(menu.style.top).toBe(`${statsRect.bottom + 4}px`);
    expect(menu.style.left).toBe(`${statsRect.left}px`);
    expect(menu.style.left, "不得落在 0（Bundle B 的形态）").not.toBe("0px");
    expect(menu.style.top).not.toBe("0px");

    vi.restoreAllMocks();
  });

  it("侧栏头部打开下拉：仍按头部按钮的锚点定位（行为不变）", async () => {
    const sidebarRect = { top: 40, bottom: 68, left: 12, right: 140 };
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        return {
          ...sidebarRect,
          x: sidebarRect.left,
          y: sidebarRect.top,
          width: sidebarRect.right - sidebarRect.left,
          height: sidebarRect.bottom - sidebarRect.top,
          toJSON: () => sidebarRect,
        } as DOMRect;
      },
    );

    renderPanel(<FilePanel />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    const menu = overlayRoot("dropdown");
    expect(menu.style.top).toBe(`${sidebarRect.bottom + 4}px`);
    expect(menu.style.left).toBe(`${sidebarRect.left}px`);
    vi.restoreAllMocks();
  });

  it("未就绪时下拉里的新建入口只打开项目创建器：无命名模态、零请求", () => {
    renderPanel(<FilePanel />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    expect(document.querySelector("[role='menu']"), "下拉本身照常打开").toBeTruthy();

    for (const item of ["sidebar.new_note", "sidebar.new_folder", "sidebar.new_from_template"]) {
      fireEvent.click(screen.getByRole("menuitem", { name: sentinel(item) }));
      expect(useUiStore.getState().projectCreatorOpen, `${item} → 打开项目创建器`).toBe(true);
      expect(inOverlay("#create-name-modal-input"), `${item} 不得打开命名模态`).toBeNull();
      expect(inOverlay("#template-note-name-input"), `${item} 不得打开模板模态`).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    }

    // 「零请求」：这条路径上唯一的请求出口是创建 mutation，它一旦跑过就会调这些服务方法。
    // 未就绪时目录查询本身都还没落定，因此除它以外不该有任何调用。
    expect(documents.create, "不得发 POST /api/notes/...").not.toHaveBeenCalled();
    expect(service.createFolder, "不得发 POST /api/folders").not.toHaveBeenCalled();
    expect(service.createNoteFromTemplate, "不得发 POST /api/templates/create-note").not.toHaveBeenCalled();
    expect(service.listTemplates, "连模板列表都不该取").not.toHaveBeenCalled();
  });

  it("未就绪卡片的创建入口只打开 store 里的开关，自己不渲染表单", () => {
    const { container } = renderPanel(<FilePanel />);
    expect(screen.getByRole("button", { name: sentinel("story.create_open_project") })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: sentinel("story.create_open_project") }));
    expect(useUiStore.getState().projectCreatorOpen).toBe(true);
    expect(container.querySelector("#story-project-setup-id")).toBeNull();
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

/**
 * Task 6 的接线：面板是树行的动作出口与四个模态的**唯一**落点。
 *
 * 这些用例补的是「请求序列单测看不到的那一半」——`mutations.test.tsx` 断言的是 hook 被调用
 * 之后发出什么请求，这里断言的是「用户点那个按钮，真的走到了那个 hook、带对了参数」。
 * 少了这一层，一个把 `onRequestDeleteFolder` 接错的实现（例如把路径与名字传反）在
 * 两套测试里都不会红。
 */
describe("FilePanel 的 CRUD 与拖拽接线", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    // 本文件消费 `useDocumentSessionStore`（面板的打开文档出口与重命名改键都走它），
    // 而它是**模块级单例**：不重置，上一条用例留下的活动条目/挂起保存会渗进下一条
    // （`AppShell.test.tsx`、`DocumentSurface.test.tsx` 都在 beforeEach 里重置它）。
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
    resetFolderTreeCacheForTests();
    service.listProjects.mockReset().mockReturnValue(new Promise(() => {}));
    service.listNotes.mockReset();
    for (const method of ["createFolder", "renameFolder", "deleteFolder", "moveNote", "moveMedia", "moveFolder"] as const) {
      service[method].mockReset().mockResolvedValue({});
    }
    service.listTemplates.mockReset().mockResolvedValue({ templates: [] });
    service.createNoteFromTemplate.mockReset().mockResolvedValue({ path: "开篇.md" });
    documents.create.mockReset().mockResolvedValue({});
    documents.read.mockReset().mockResolvedValue({ path: "第一卷/新章.md", content: "" });
    documents.save.mockReset().mockResolvedValue({});
    documents.remove.mockReset().mockResolvedValue({});
  });

  /** 等到**树真的渲染出来**（`renderReadyPanel` 只等到工具条，笔记查询可能还没落定）。 */
  async function renderReadyTree() {
    const view = await renderReadyPanel();
    await waitFor(() => expect(view.container.querySelector(".folder-item[data-path='第一卷']")).toBeTruthy());
    return view;
  }

  /** 展开「第一卷」，让它的子笔记出现（折叠态下子行根本不渲染）。 */
  async function expandFirstFolder(container: HTMLElement) {
    fireEvent.click(container.querySelector(".folder-item[data-path='第一卷']") as HTMLElement);
    await waitFor(() => expect(container.querySelector(".note-item[data-path='第一卷/第一幕.md']")).toBeTruthy());
  }

  /** 行内按钮按 `[data-path]` 作用域取——行名与删除按钮名是子串关系，裸的 role+name 会同时命中。 */
  function rowButton(container: HTMLElement, selector: string, name: string) {
    const row = container.querySelector(selector) as HTMLElement;
    expect(row, `行 ${selector} 不存在`).toBeTruthy();
    return within(row).getByRole("button", { name });
  }

  it("删除文件夹：先出确认框（文案含目录名），确认后才发请求；成功不重取整树", async () => {
    const { container } = await renderReadyTree();
    // 挂载时的一次取数，也是「有没有重取」的基线。
    expect(service.listNotes).toHaveBeenCalledTimes(1);

    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.delete_folder_for")));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.textContent).toContain(sentinel("folders.confirm_delete"));
    // 标题：面板这三处删除（目录/笔记/媒体）旧版都**不传** title，因此回落到
    // `common.confirm_title`（`app.js:11348` 的 `title || t('common.confirm_title')`）。
    // 精确相等这一条已经蕴含「非空」（`sentinel("common.confirm_title")` 永远不是空串），
    // 因此这里**刻意不写** `.not.toBe("")`——它是被蕴含的，加进来只是看起来更严的假覆盖。
    expect(inOverlay("#confirm-modal-title")?.textContent).toBe(sentinel("common.confirm_title"));
    // 未确认之前一个请求都不发（旧版是 `await this.confirmModalAsk(...)` 之后才动）。
    expect(service.deleteFolder).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: sentinel("common.delete") }));
    await waitFor(() => expect(service.deleteFolder).toHaveBeenCalledWith("p1", "第一卷"));
    expect(service.listNotes, "成功路径不重取整树（旧版成功路径也不重拉）").toHaveBeenCalledTimes(1);
  });

  it("确认框点取消不发请求", async () => {
    const { container } = await renderReadyTree();
    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.delete_folder_for")));
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.cancel") }));
    expect(service.deleteFolder).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("删除笔记走 DELETE /api/notes/{path}（按行作用域取按钮，确认文案是笔记那条 key）", async () => {
    const { container } = await renderReadyTree();
    await expandFirstFolder(container);

    fireEvent.click(rowButton(container, ".note-item[data-path='第一卷/第一幕.md']", sentinel("sidebar.delete_file_for")));
    expect(screen.getByRole("alertdialog").textContent).toContain(sentinel("notes.confirm_delete"));
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.delete") }));
    await waitFor(() => expect(documents.remove).toHaveBeenCalledWith("p1", "第一卷/第一幕.md"));
  });

  it("重命名文件夹：模态标题/描述来自重命名那组 key，提交带 oldPath 与新路径", async () => {
    const { container } = await renderReadyTree();
    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.rename_folder_for")));

    expect(screen.getByText(sentinel("folders.rename_modal_title"))).toBeTruthy();
    expect(screen.getByText(sentinel("folders.rename_modal_description"))).toBeTruthy();
    const input = screen.getByLabelText(sentinel("folders.rename_modal_label")) as HTMLInputElement;
    // 初始输入框里是旧名（旧版 `renameFolderInput = currentName`）。
    expect(input.value).toBe("第一卷");

    fireEvent.change(input, { target: { value: "第二卷" } });
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.rename") }));
    await waitFor(() => expect(service.renameFolder).toHaveBeenCalledWith("p1", "第一卷", "第二卷"));
    // 成功后模态关闭（旧版 `if (ok) this.closeRenameFolderModal()`）。
    await waitFor(() => expect(screen.queryByLabelText(sentinel("folders.rename_modal_label"))).toBeNull());
  });

  it("新建文档后**打开它**：编辑会话拿到 mutation 的正文，且不为它多发一次 GET", async () => {
    // 旧版 `_finalizeCreateNote` → `loadNote` 会打开新建的文档。正文来自 mutation 里那次
    // `POST` 之后的 `GET`（`documents.read` 的返回值），因此会话这边**不得**再读一次。
    documents.read.mockResolvedValue({ path: "第一卷/新章.md", content: "# 新章", metadata: { revision_id: "rev-7" } });
    const { container } = await renderReadyTree();
    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.new_note_in_folder")));
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_note") }));
    fireEvent.change(inOverlay("#create-name-modal-input") as HTMLInputElement, { target: { value: "新章" } });
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));

    await waitFor(() => expect(useDocumentSessionStore.getState().getActive()?.path).toBe("第一卷/新章.md"));
    const active = useDocumentSessionStore.getState().getActive();
    // 编辑面渲染的就是这一篇，内容是 mutation 返回的那份。
    expect(active?.draft).toBe("# 新章");
    expect(active?.sourceRevision).toBe("rev-7");
    expect(active?.dirty).toBe(false);
    // **只有一次** `GET /api/notes/第一卷/新章.md`（mutation 那次）；会话不再补一次。
    const readsForNew = () =>
      documents.read.mock.calls.filter(([, path]) => path === "第一卷/新章.md").length;
    expect(readsForNew()).toBe(1);
  });

  it("在目录里新建文档：下拉 → 命名模态（提示文案是「在 X 中创建」那条）→ POST 到该目录", async () => {
    const { container } = await renderReadyTree();
    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.new_note_in_folder")));

    expect(inOverlay("[role='menu']")).toBeTruthy();
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_note") }));

    // 有显式上下文 → 走 `notes.prompt_name_in_folder`，不是 `prompt_name_with_path`。
    expect(document.body.textContent).toContain(sentinel("notes.prompt_name_in_folder"));
    const input = inOverlay("#create-name-modal-input") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "新章" } });
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));

    await waitFor(() => expect(documents.create).toHaveBeenCalledWith("p1", "第一卷/新章.md"));
  });

  /**
   * 面板的新建路径也要把 `{{name}}` 真的插进去（旧版 `app.js:11202` 传的是**完整笔记路径**，
   * 含目录与 `.md`——与目录那条只传目录名不同，两处都照旧版走）。
   * 哨兵字典下测不到插值，所以这一条用 overrides 换成带占位符的真实词条。
   */
  it("新建时命中已存在的文档：不发请求，且提示里带真实路径（不是字面量 {{name}}）", async () => {
    installSentinelDictionary(KEYS, {
      "notes.already_exists": REAL_ALREADY_EXISTS,
    });
    const { container } = await renderReadyTree();
    fireEvent.click(
      within(container.querySelector("#sidebar-project-root") as HTMLElement).getByRole("button", {
        name: sentinel("sidebar.new_note"),
      }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_note") }));
    fireEvent.change(inOverlay("#create-name-modal-input") as HTMLInputElement, {
      target: { value: "草稿" },
    });
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));

    await waitFor(() => expect(inOverlay("[role='alert']")).toBeTruthy());
    const alert = inOverlay("[role='alert']")!;
    expect(alert.textContent, "旧版传的是完整笔记路径").toBe(
      '此位置已存在名为 "草稿.md" 的文档。\n请选择一个不同的名称。',
    );
    expect(documents.create, "已存在时必须一个请求都不发").not.toHaveBeenCalled();
  });

  it("在项目根新建文件夹：走 validatePath（允许斜杠建多级），POST 的 path 是整条路径", async () => {
    const { container } = await renderReadyTree();
    // 项目根的 `+` 把上下文设成 ''（显式根），因此新建走 `validatePath`。
    fireEvent.click(within(container.querySelector("#sidebar-project-root") as HTMLElement).getByRole("button", { name: sentinel("sidebar.new_note") }));
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_folder") }));
    expect(document.body.textContent).toContain(sentinel("folders.prompt_name_with_path"));

    const input = inOverlay("#create-name-modal-input") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "卷二//第二幕/" } });
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.create") }));
    await waitFor(() => expect(service.createFolder).toHaveBeenCalledWith("p1", "卷二/第二幕"));
  });

  it("新建下拉里的「从模板新建」打开模板模态（不再落到命名模态上）", async () => {
    const { container } = await renderReadyTree();
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_from_template") }));

    expect(document.body.textContent).toContain(sentinel("templates.create_from_template"));
    expect(inOverlay("#template-note-name-input")).toBeTruthy();
    // 命名模态**不该**同时出现：两个模态叠在一起会让「确认」落到看不见的那一个上。
    expect(inOverlay("#create-name-modal-input")).toBeNull();
  });

  it("下拉里的「新建项目」打开的是那唯一一个项目创建表单的开关", async () => {
    await renderReadyTree();
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("story.new_project") }));
    expect(useUiStore.getState().projectCreatorOpen).toBe(true);
  });

  it("把根层的笔记拖到根拖拽区是旧版的 no-op（路径没变就不发请求）", async () => {
    const { container } = await renderReadyTree();
    act(() => {
      useUiStore.setState({ draggedItem: { path: "草稿.md", kind: "note" } });
    });
    fireEvent.drop(container.querySelector("#sidebar-drag-zone") as HTMLElement);
    expect(service.moveNote).not.toHaveBeenCalled();
  });

  it("把嵌套目录里的笔记拖到根拖拽区：发 /api/notes/move 且成功后不重取整树", async () => {
    const { container } = await renderReadyTree();
    expect(service.listNotes).toHaveBeenCalledTimes(1);
    act(() => {
      useUiStore.setState({ draggedItem: { path: "第一卷/第一幕.md", kind: "note" } });
    });
    fireEvent.drop(container.querySelector("#sidebar-drag-zone") as HTMLElement);

    await waitFor(() => expect(service.moveNote).toHaveBeenCalledWith("p1", "第一卷/第一幕.md", "第一幕.md"));
    expect(service.listNotes, "移动成功不重取整树").toHaveBeenCalledTimes(1);
  });

  it("把笔记拖到目录行上：目标目录是那一行，不是项目根", async () => {
    const { container } = await renderReadyTree();
    act(() => {
      useUiStore.setState({ draggedItem: { path: "草稿.md", kind: "note" } });
    });
    fireEvent.drop(container.querySelector(".folder-item[data-path='第一卷']") as HTMLElement);
    await waitFor(() => expect(service.moveNote).toHaveBeenCalledWith("p1", "草稿.md", "第一卷/草稿.md"));
  });

  it("媒体条目拖拽走 /api/media/move（端点由 kind 决定，不是全部当笔记）", async () => {
    const { container } = await renderReadyTree();
    act(() => {
      useUiStore.setState({ draggedItem: { path: "第一卷/图.png", kind: "media" } });
    });
    fireEvent.drop(container.querySelector("#sidebar-drag-zone") as HTMLElement);
    await waitFor(() => expect(service.moveMedia).toHaveBeenCalledWith("p1", "第一卷/图.png", "图.png"));
    expect(service.moveNote).not.toHaveBeenCalled();
  });

  /**
   * **C2 的结构判据**（jsdom 能做的那一半）：四个浮层都必须挂到 `document.body` 上，
   * 侧栏容器里**一个都不留**。留在侧栏里时，`md:translate-x-0`（Tailwind v4 生成的是
   * `translate` **属性**）会让侧栏成为 `fixed` 的包含块——`fixed inset-0` 量到的是侧栏那一列；
   * 折叠时 `md:invisible` 还会让整个浮层看不见也点不动（「删除项目」的按钮在主内容区，
   * 于是那一次确认静默失效）。浏览器侧的证据见报告 §「C2 浏览器验证」。
   */
  it("四个浮层都 portal 到 body，侧栏容器里一个都不留", async () => {
    const { container } = await renderReadyTree();

    // 下拉
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    overlayRoot("dropdown");
    // 命名模态
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_note") }));
    overlayRoot("name");
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.cancel") }));
    // 模板模态
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.new_button") }));
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_from_template") }));
    overlayRoot("template");
    fireEvent.click(screen.getByRole("button", { name: sentinel("common.cancel") }));
    // 确认框
    fireEvent.click(rowButton(container, ".folder-item[data-path='第一卷']", sentinel("sidebar.delete_folder_for")));
    overlayRoot("confirm");

    expect(
      container.querySelectorAll("[data-overlay]"),
      "浮层不得留在侧栏容器内部（会被 translate/overflow/invisible 困住）",
    ).toHaveLength(0);
    expect(document.querySelectorAll("[data-overlay]")).toHaveLength(1);
  });

  it("面板级错误在树上方渲染成 role=alert（每个失败都有文本）", async () => {
    const { container } = await renderReadyTree();
    act(() => {
      useUiStore.setState({ panelError: "Both oldPath and newPath required" });
    });
    await waitFor(() =>
      expect(container.querySelector("[role='alert']")?.textContent).toContain("Both oldPath and newPath required"),
    );
  });
});

/**
 * Task 5 的实测缺陷（评审要求在**组件测试**里收口）：项目创建器的两个实例。
 *
 * 面板的未就绪卡片与主内容区的闸门各自渲染一份 `ProjectCreator` 时，两处都打开会在
 * DOM 里留下 2 个 `#story-project-setup-id`——严格模式定位器会直接抛错。旧版只有一个
 * 创建面（`openStoryProjectCreator()`，`app.js:2784-2797`）。
 */
describe("项目创建面只有一个", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    // 本文件消费 `useDocumentSessionStore`（面板的打开文档出口与重命名改键都走它），
    // 而它是**模块级单例**：不重置，上一条用例留下的活动条目/挂起保存会渗进下一条
    // （`AppShell.test.tsx`、`DocumentSurface.test.tsx` 都在 beforeEach 里重置它）。
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
    resetFolderTreeCacheForTests();
    service.listProjects.mockReset().mockReturnValue(new Promise(() => {}));
    service.listNotes.mockReset();
  });

  it("面板卡片与主内容区闸门是两个入口、一个表单实例", () => {
    renderPanel(
      <>
        <FilePanel />
        <WorkspaceMain />
      </>,
    );

    // 两个入口都在（同名按钮各一个：侧栏卡片 + 主内容区闸门）。
    const entries = screen.getAllByRole("button", { name: sentinel("story.create_open_project") });
    expect(entries, "两个入口都必须存在，否则「两个入口一个表单」这句话是空的").toHaveLength(2);

    fireEvent.click(entries[0]);
    fireEvent.click(entries[1]);

    expect(useUiStore.getState().projectCreatorOpen).toBe(true);
    expect(
      document.querySelectorAll("#story-project-setup-id").length,
      "两处入口指向的是同一个表单实例：DOM 里只能有一个 id",
    ).toBe(1);
  });

  it("未认领项目的「认领」入口切到认领模式（这条分支在本切片可达，必须接上）", async () => {
    service.listProjects.mockResolvedValue({
      projects: [],
      unclaimed_projects: [{ id: "旧作.v1", has_story_data: true }],
    });
    renderPanel(<WorkspaceMain />);

    const claim = await screen.findByRole("button", { name: /旧作\.v1/ });
    fireEvent.click(claim);

    expect(useUiStore.getState().projectCreatorOpen).toBe(true);
    expect(useUiStore.getState().projectCreatorClaimId).toBe("旧作.v1");
    expect(document.querySelectorAll("#story-project-setup-id").length).toBe(1);
  });
});

/**
 * 确认框也只有一个实例——这条是实测出来的**回归**，不是假想。
 *
 * Task 3 在 `ProjectPanel` 里留过一个「最小确认框」并注明「Task 6 会用完整的 ConfirmModal
 * 接管」。Task 6 加上全局 ConfirmModal 之后，点「删除项目」会同时出现**两个**确认面
 * （浏览器实测：`[role='alertdialog']` 1 个 + `[role='dialog']` 1 个），而覆盖层
 * （`z-1250`）盖住内联的那个、它自己的按钮又**没有**绑定动作——结果是「点确认什么都不发生」，
 * 删除项目彻底不可达。
 *
 * 处置：确认框只由 `FilePanel` 渲染一份，动作作为 `askConfirm` 的第二个参数交给它；
 * `ProjectPanel` 里那份内联确认框删除。
 */
describe("确认框只有一个", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    // 本文件消费 `useDocumentSessionStore`（面板的打开文档出口与重命名改键都走它），
    // 而它是**模块级单例**：不重置，上一条用例留下的活动条目/挂起保存会渗进下一条
    // （`AppShell.test.tsx`、`DocumentSurface.test.tsx` 都在 beforeEach 里重置它）。
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
    resetFolderTreeCacheForTests();
    service.listProjects.mockReset().mockResolvedValue(READY_PROJECTS);
    service.listNotes.mockReset().mockResolvedValue(READY_NOTES);
    service.deleteProject.mockReset().mockResolvedValue({});
    localStorage.setItem("storyProjectId", "p1");
  });

  it("删除项目：确认面只有一个，且点确认真的发出 DELETE", async () => {
    renderPanel(
      <>
        <FilePanel />
        <WorkspaceMain />
      </>,
    );
    const deleteProject = await screen.findByRole("button", { name: sentinel("story.delete_project") });
    fireEvent.click(deleteProject);

    // 确认面**恰好一个**（旧版 `confirmModalAsk` 也只有一个框）。
    expect(document.querySelectorAll("[role='alertdialog']")).toHaveLength(1);
    expect(
      document.querySelectorAll("[role='dialog']"),
      "内联的第二份确认框必须已经删掉，否则它在覆盖层之下永远点不到",
    ).toHaveLength(0);
    expect(screen.getByRole("alertdialog").textContent).toContain(sentinel("story.delete_project_confirm"));
    // 标题按旧版透传 `story.delete_project_title`（`app.js:6317`），不是默认的「确认」。
    expect(inOverlay("#confirm-modal-title")?.textContent).toBe(sentinel("story.delete_project_title"));

    fireEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", {
        name: sentinel("story.delete_project_confirm_button"),
      }),
    );
    // 关键：动作必须真的执行（这正是「覆盖层上的按钮没有动作」时静默失败的那一步）。
    await waitFor(() => expect(service.deleteProject).toHaveBeenCalledWith("p1"));
  });
});
