import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import AppShell from "./AppShell";
import { resolveMobileFilesTabAction } from "./mobile-tabs";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

// Testing Library 的 cleanup 由 vitest.config.mjs 的 setupFiles（src/test-setup.ts）统一登记，
// 不再逐文件重复。

describe("AppShell", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary(["sidebar.files", "sidebar.workspace_navigation"]);
  });

  it("保留 data-react-app 与同级的中英混排探针", () => {
    const { container } = render(<AppShell />);
    expect(container.querySelector("[data-react-app='true']")).toBeTruthy();
    // 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。
    expect(container.querySelector("[data-cjk-sample='true']")?.textContent).toContain("汉字渲染检验");
  });

  it("未选项目时主内容区显示项目闸门，而不是空页面", () => {
    render(<AppShell />);
    expect(screen.getByRole("status")).toBeTruthy();
  });

  it("侧栏折叠时不给把手与面板留位置（宽度变量置 0，面板仍挂载）", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    const { container } = render(<AppShell />);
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
