import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import AppShell from "./AppShell";
import { resolveMobileFilesTabAction } from "./mobile-tabs";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

// Testing Library 的自动清理靠测试运行器的**全局** `afterEach` 注册，而本仓的
// vitest.config.mjs 没有开 `globals`，那条路径不会生效。少了这行，第二条用例的
// `getByRole("status")` 会同时命中上一条用例留下的主内容区（"Found multiple elements"）。
afterEach(cleanup);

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

  it("侧栏折叠时不给把手与面板留位置", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    const { container } = render(<AppShell />);
    expect(container.querySelector("[data-testid='sidebar-resizer']")).toBeNull();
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
