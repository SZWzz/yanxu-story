import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import AppShell from "./AppShell";
import MobileTabs from "./MobileTabs";
import { resolveMobileFilesTabAction } from "./mobile-tabs";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import {
  resetDocumentReaderForTests,
  setDocumentReaderForTests,
  useDocumentSessionStore,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";

// Testing Library 的 cleanup 由 vitest.config.mjs 的 setupFiles（src/test-setup.ts）统一登记，
// 不再逐文件重复。

// Task 3 起主内容区（WorkspaceMain）消费 React Query，因此外壳测试必须提供 client。
// `enabled: false` 是刻意的：这里测的是**外壳的 DOM 契约**，不是取数行为；让查询真的跑起来
// 会在 jsdom 里对 `http://storyide.local/api/story/projects` 发一次注定失败的请求，
// 把无关的网络噪声混进外壳断言。
function shell(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } });
  return render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}

describe("AppShell", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(["sidebar.files", "sidebar.workspace_navigation"]);
  });

  it("保留 data-react-app 与同级的中英混排探针", () => {
    const { container } = shell(<AppShell />);
    expect(container.querySelector("[data-react-app='true']")).toBeTruthy();
    // 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。
    expect(container.querySelector("[data-cjk-sample='true']")?.textContent).toContain("汉字渲染检验");
  });

  it("未选项目时主内容区显示项目闸门，而不是空页面", () => {
    const { container } = shell(<AppShell />);
    // Task 2 的 `role="status"` 占位已由 Task 3 的闸门本体取代（闸门的 `aria-live="polite"`
    // 才是它的可访问性契约），因此这里断言闸门本身而不是占位角色。
    expect(container.querySelector("#story-project-gate")).toBeTruthy();
  });

  it("侧栏折叠时不给把手与面板留位置（宽度变量置 0，面板仍挂载）", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    const { container } = shell(<AppShell />);
    expect(container.querySelector("[data-testid='sidebar-resizer']")).toBeNull();
    // 面板内容**不**因折叠而卸载（卸载会让跨到移动端的用户看到一个空抽屉）。
    expect(container.querySelector("#sidebar-file-panel")).toBeTruthy();
    // 折叠的几何：jsdom 不做布局，所以断言内联自定义属性本身，而不是像素宽度。
    // 「收干净」的视觉效果由 `--sidebar-w: 0px` + `md:invisible` + `overflow-hidden` 共同完成。
    const sidebar = container.querySelector("[data-testid='workspace-sidebar']");
    expect(sidebar?.getAttribute("style")).toContain("--sidebar-w: 0px");
  });
});

/**
 * Quick Switcher 的**挂载点**（Task 9）。这一层只有外壳能测：浮层是跨两种主内容视图
 * 的全局浮层，数据来自文件树那条共用的 `['notes', projectId]` 查询——而
 * `QuickSwitcher.test.tsx` 是纯展示组件的用例（自己喂 props），
 * `use-global-shortcuts.test.ts` 只到「开关被翻开」为止。少了本组，
 * 「快捷键翻了开关但外壳没有渲染浮层」「浮层渲染了但结果不是那条共用的查询」两种断线
 * 都不会红：前者让 Ctrl+Alt+P 变成静默 no-op，后者会多打一条 `GET /api/notes`。
 *
 * 缓存**预置**而不是打桩 service：`['projects']` 与 `['notes', p1]` 都是
 * `staleTime: Infinity` 的新鲜数据，因此一次网络请求都不会发（与上面 `shell()`
 * 禁用查询的用意相同：外壳断言里不混进网络噪声）。
 */
describe("Quick Switcher 的挂载（AppShell）", () => {
  const NOTES_KEY = ["notes", "p1"];
  const ROWS = [
    { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
    { path: "第二幕.md", name: "第二幕", type: "note" },
  ];

  function mountedShell() {
    localStorage.setItem("storyProjectId", "p1");
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    client.setQueryData(["projects"], {
      projects: [{ id: "p1", name: "作品" }],
      unclaimed_projects: [],
    });
    client.setQueryData(NOTES_KEY, {
      project_id: "p1",
      project_root: { id: "p1", path: "" },
      notes: ROWS,
      folders: [],
    });
    const view = render(
      <QueryClientProvider client={client}>
        <AppShell />
      </QueryClientProvider>,
    );
    return { ...view, client };
  }

  const switcher = () => document.querySelector("[data-overlay='quick-switcher']");
  const quickRows = () => Array.from(document.querySelectorAll("[data-quick-switcher-item]"));

  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    useDocumentSessionStore.getState().resetForTests();
    // 正文读取替身：点结果会走 `requestOpen`（真实实现会去 fetch），这里只要「登记了哪一篇」。
    setDocumentReaderForTests(async () => ({ content: "正文" }));
    installSentinelDictionary([
      "sidebar.files", "sidebar.workspace_navigation",
      "quick_switcher.placeholder", "quick_switcher.no_results", "quick_switcher.recent_hint",
      "quick_switcher.navigate", "quick_switcher.open", "quick_switcher.close",
    ]);
  });

  afterEach(() => {
    resetDocumentReaderForTests();
  });

  it("Ctrl/Cmd+Alt+P 打开浮层，结果来自共用的 notes 查询，选中一条即打开该文档并关闭", async () => {
    const { client } = mountedShell();
    expect(switcher(), "初始不挂载").toBeNull();

    fireEvent.keyDown(document.body, { key: "p", metaKey: true, altKey: true });
    const overlay = switcher();
    expect(overlay, "快捷键必须真的把浮层渲染出来").toBeTruthy();
    expect(quickRows().map((row) => row.getAttribute("title"))).toEqual([
      "第一卷/开篇.md",
      "第二幕.md",
    ]);

    fireEvent.click(quickRows()[0]);
    // 旧版 `selectQuickSwitcherNote`：先 `loadNote(path)` 再 `closeQuickSwitcher()`。
    await waitFor(() => expect(useDocumentSessionStore.getState().getActive()?.path).toBe("第一卷/开篇.md"));
    expect(switcher(), "选中之后浮层必须关闭").toBeNull();
    expect(useUiStore.getState().quickSwitcherOpen).toBe(false);
    // **不含 `notes` 的第二个查询**：外壳 + 面板 + 首页 + 浮层各自调用 `useNotesQuery`，
    // 全部落在 `['notes', 'p1']` 这一条上。浮层自己再开一个 `useQuery`（哪怕 key 只差一点、
    // 哪怕暂时 `enabled: false`）都会在这里露出来——那等于打开浮层时多打一条
    // `GET /api/notes`，旧版没有这条请求。
    // 刻意**不**断言「缓存里恰好只有这两条 key」（评审 Minor）：将来任何新增查询——即便
    // 与笔记无关、即便禁用——都会把那条断言变红，而它与本用例要守的性质无关。
    const keys = client.getQueryCache().getAll().map((query) => JSON.stringify(query.queryKey));
    expect(keys.filter((key) => key.includes("notes"))).toEqual([JSON.stringify(["notes", "p1"])]);
  });

  it("Escape 关闭浮层（键盘处理挂在 document 上，焦点不必在输入框里）", () => {
    mountedShell();
    // `act` 是必须的：store 的 set 直接触发 React 重渲染，同步断言前得让它落地。
    act(() => useUiStore.getState().setQuickSwitcherOpen(true));
    expect(switcher()).toBeTruthy();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(switcher()).toBeNull();
    expect(useUiStore.getState().quickSwitcherOpen).toBe(false);
  });

  /**
   * 评审 I3：快捷键在浮层**已经开着**时再按一次，旧版 `openQuickSwitcher`
   * （`app.js:14433-14444`）**每次调用都无条件**清空 `quickSwitcherQuery`、把
   * `quickSwitcherIndex` 归 0；新版浮层是条件渲染的，`true → true` 不会重挂，
   * 查询词与选中项就留了下来。这里按「开着 → 输入 → 移动选中 → 再按一次」实测。
   */
  it("浮层已开着时再按一次 Ctrl/Cmd+Alt+P：查询词清空、选中项归 0、焦点回到输入框（旧版每次打开都重置）", () => {
    mountedShell();
    fireEvent.keyDown(document.body, { key: "p", ctrlKey: true, altKey: true });
    const input = document.querySelector("#quickSwitcherInput") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "第二幕" } });
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(document.querySelectorAll("[data-quick-switcher-item]")).toHaveLength(1);

    fireEvent.keyDown(document.body, { key: "p", ctrlKey: true, altKey: true });

    const after = document.querySelector("#quickSwitcherInput") as HTMLInputElement;
    expect(after.value, "查询词必须被清空").toBe("");
    expect(document.querySelectorAll("[data-quick-switcher-item]")).toHaveLength(2);
    expect(
      document.querySelector(".quick-switcher-selected")?.getAttribute("title"),
      "选中项必须回到第 0 条",
    ).toBe("第一卷/开篇.md");
    expect(document.activeElement, "旧版每次打开都重新 focus 输入框").toBe(after);
  });

  /**
   * 评审 I4：未就绪项目时按 `Ctrl/Cmd+Alt+N/F`，旧版走
   * `requireProjectForDocumentAction`（`app.js:2839-2843`）——**打开项目创建器**、
   * 返回 false，命名模态根本不出现，因此这条路径上**一条请求都不会发**。
   * 少了这道守卫，命名模态是可提交的，Oracle 的「无项目 → Ctrl+Alt+N → 输入 → 回车」
   * 用例里旧版零 POST、新版却有。
   */
  it("未就绪项目：Ctrl/Cmd+Alt+N 只打开项目创建器，不打开命名模态、不发任何请求", () => {
    localStorage.removeItem("storyProjectId");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    client.setQueryData(["projects"], { projects: [], unclaimed_projects: [] });
    render(
      <QueryClientProvider client={client}>
        <AppShell />
      </QueryClientProvider>,
    );

    fireEvent.keyDown(document.body, { key: "n", ctrlKey: true, altKey: true });

    // **本用例真正钉的是这两条**：「命名模态不存在」+「项目创建器打开了」。
    // 一次按键唯一可能发请求的路径就是命名模态的提交（`createNote.mutate` → POST），
    // 模态既然不存在，这条键路径上就没有任何请求可言——所以「零请求」是这两条的推论，
    // 不需要另外断言。
    //
    // 曾经这里还有一条 `expect(client.getMutationCache().getAll()).toHaveLength(0)`：它是
    // **恒真**的（本用例没有任何 submit，mutation 缓存永远是空的），删掉它是因为它把
    // 「零请求」这句话挂在一条不可能失败的断言上——那比不写更坏。
    expect(document.querySelector("[data-overlay='name']"), "命名模态不得出现").toBeNull();
    expect(document.querySelector("#story-project-setup-id"), "必须打开唯一的项目创建器").toBeTruthy();
    // 反证：这条断言对「什么都不做的实现」也成立，所以再确认创建器确实是被这次按键打开的。
    expect(useUiStore.getState().projectCreatorOpen).toBe(true);
  });
});

describe("resolveMobileFilesTabAction", () => {
  it("正文打开时回到内容所在目录（不是项目根）", () => {
    expect(
      resolveMobileFilesTabAction({
        currentNote: "第一卷/第一幕/开篇.md",
        currentMedia: "",
        selectedHomepageFolder: "",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "openHomepageFolder", folder: "第一卷/第一幕" });
  });

  it("根目录笔记回到根；没有正文时切换抽屉", () => {
    expect(
      resolveMobileFilesTabAction({
        currentNote: "开篇.md",
        currentMedia: "",
        selectedHomepageFolder: "第一卷",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "openHomepageFolder", folder: "" });
    expect(
      resolveMobileFilesTabAction({
        currentNote: "",
        currentMedia: "",
        selectedHomepageFolder: "第一卷",
        mobileSidebarOpen: false,
      }),
    ).toEqual({ kind: "toggleDrawer" });
  });
});

/**
 * `MobileTabs` 的**组件级**用例：`resolveMobileFilesTabAction` 的纯函数用例证明不了
 * 「`currentNote` 到底接没接上」——Task 7 之前它恒为空串，那时纯函数用例照样全绿
 * （它们自己喂参数），而移动端 Files 标签在任何情况下都只会切抽屉。
 *
 * 这里的三条断言分别钉住那条分支的三件必做事：换到**内容所在目录**（不是项目根）、
 * 关掉当前文档、把地址写回 `/`。少任何一件，「返回笔记所在目录」都是半截的：
 * 不关文档则页面毫无变化（唯一的退出正文入口失效），不写历史则刷新会重新打开那篇笔记。
 */
describe("MobileTabs（底部 Files 标签）", () => {
  let pushState: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    useDocumentSessionStore.getState().resetForTests();
    installSentinelDictionary(["sidebar.files", "sidebar.workspace_navigation"]);
    pushState = vi.spyOn(window.history, "pushState");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("有打开文档时点 Files：回到该文档所在目录、关掉文档、地址写回 /", () => {
    // 当前首页目录刻意设成**别处**：若实现走的是 `toggleDrawer`（`currentNote` 没接上时的
    // 行为），这个值不会变，断言立刻红。
    useUiStore.getState().goToHomepageFolder("别处");
    useDocumentSessionStore.getState().requestOpen("p1", "第一卷/第一幕/开篇.md");
    // **抽屉先置 true**：这条原来断言 `mobileSidebarOpen === false`，而 store 的初值就是
    // `false`——恒真，删掉这一支的 `setMobileSidebarOpen(false)` 也照样绿。
    // 旧版 `mobileFilesTabClick` 的这一支确实关抽屉（`app.js:15060` 的
    // `this.mobileSidebarOpen = false;`），说明文字因此也一并改正（原文写的是「这一支不动抽屉」）。
    useUiStore.getState().setMobileSidebarOpen(true);

    render(<MobileTabs />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.files") }));

    expect(useUiStore.getState().selectedHomepageFolder).toBe("第一卷/第一幕");
    expect(useDocumentSessionStore.getState().activeKey, "必须关掉当前文档").toBe("");
    expect(useUiStore.getState().mobileSidebarOpen, "旧版这一支会关掉抽屉（app.js:15060）").toBe(false);
    expect(pushState).toHaveBeenCalledWith({ homepageFolder: "第一卷/第一幕" }, "", "/");
  });

  it("没有打开文档时点 Files：切抽屉，目录不动、不关文档、不写历史", () => {
    useUiStore.getState().goToHomepageFolder("第一卷");

    render(<MobileTabs />);
    fireEvent.click(screen.getByRole("button", { name: sentinel("sidebar.files") }));

    expect(useUiStore.getState().mobileSidebarOpen).toBe(true);
    expect(useUiStore.getState().selectedHomepageFolder).toBe("第一卷");
    expect(pushState, "这一支是抽屉开关，不产生历史条目").not.toHaveBeenCalled();
  });
});
