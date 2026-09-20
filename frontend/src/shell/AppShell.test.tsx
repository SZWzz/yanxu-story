import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import AppShell from "./AppShell";
import MobileTabs from "./MobileTabs";
import { resolveMobileFilesTabAction } from "./mobile-tabs";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useDocumentSessionStore } from "@app/state/document-session";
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
