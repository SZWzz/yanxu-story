import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import IconRail from "./IconRail";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

// Testing Library 的自动清理靠测试运行器的**全局** `afterEach` 注册，而本仓的
// vitest.config.mjs 没有开 `globals`，那条路径不会生效。这里显式登记，避免文件内
// 第二次 render 之后 `screen` 同时命中上一次挂载的节点。
afterEach(cleanup);

describe("IconRail", () => {
  beforeEach(() => {
    useUiStore.getState().resetForTests();
    installSentinelDictionary([
      "sidebar.workspace_navigation",
      "sidebar.files",
      "sidebar.new_button",
    ]);
  });

  it("rail 是可访问名正确的 navigation 地标", () => {
    render(<IconRail />);
    const rail = screen.getByRole("navigation", { name: sentinel("sidebar.workspace_navigation") });
    expect(rail.getAttribute("data-surface")).toBe("workspace-navigation");
  });

  it("只渲染本切片已迁移的入口：files；不渲染禁用态占位", () => {
    const { container } = render(<IconRail />);
    // 故事面板、设置齿轮、Agent 入口随各自切片加入——不渲染「灰掉的」占位（死按钮比缺席更糟）。
    expect(container.querySelectorAll("[data-nav-icon]")).toHaveLength(2); // files + panel-toggle
    expect(container.querySelector('[data-nav-icon="files"]')).toBeTruthy();
    expect(container.querySelector('[data-nav-icon="settings"]')).toBeNull();
    expect(container.querySelector('[data-nav-icon="story-world"]')).toBeNull();
  });

  it("图标按钮带 data-icon-role，且可访问名来自 t()", () => {
    const { container } = render(<IconRail />);
    const button = container.querySelector('[data-nav-icon="files"]');
    expect(button?.getAttribute("data-icon-role")).toBe("file-folder");
    expect(button?.getAttribute("aria-label")).toBe(sentinel("sidebar.files"));
  });

  it("面板切换后 active 状态与 aria-current 更新", () => {
    const { container, rerender } = render(<IconRail />);
    expect(container.querySelector('[data-nav-icon="files"]')?.getAttribute("aria-current")).toBe("page");
    useUiStore.setState({ activePanel: "settings", sidebarPanelCollapsed: false });
    rerender(<IconRail />);
    expect(container.querySelector('[data-nav-icon="files"]')?.getAttribute("aria-current")).toBeNull();
  });
});
