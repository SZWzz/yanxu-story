import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import SidebarResizer from "./SidebarResizer";
import { clampSidebarWidth } from "./sidebar-width";
import { useUiStore } from "@app/state/ui-store";

// Testing Library 的 cleanup 由 vitest.config.mjs 的 setupFiles（src/test-setup.ts）统一登记，
// 不再逐文件重复。

describe("clampSidebarWidth", () => {
  it("夹取在 200–600，非法值回落默认宽度", () => {
    expect(clampSidebarWidth(150)).toBe(200);
    expect(clampSidebarWidth(700)).toBe(600);
    expect(clampSidebarWidth(321.4)).toBe(321);
    expect(clampSidebarWidth(Number.NaN)).toBe(256);
  });
});

describe("SidebarResizer", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
  });

  it("拖拽改变宽度、松手才落盘（拖拽中不刷 localStorage）", () => {
    render(<SidebarResizer />);
    const handle = screen.getByTestId("sidebar-resizer");

    fireEvent.mouseDown(handle, { clientX: 256 });
    fireEvent.mouseMove(document, { clientX: 400 });
    expect(useUiStore.getState().sidebarWidth).toBe(400);
    expect(localStorage.getItem("sidebarWidth")).toBeNull();

    fireEvent.mouseMove(document, { clientX: 9_000 });
    expect(useUiStore.getState().sidebarWidth).toBe(600); // 夹取

    fireEvent.mouseUp(document, { clientX: 600 });
    expect(localStorage.getItem("sidebarWidth")).toBe("600");
    expect(useUiStore.getState().isResizing).toBe(false);
  });

  it("拖拽中禁止选中页面文字（松手后恢复）", () => {
    render(<SidebarResizer />);
    fireEvent.mouseDown(screen.getByTestId("sidebar-resizer"), { clientX: 256 });
    expect(document.body.style.userSelect).toBe("none");
    fireEvent.mouseUp(document, { clientX: 256 });
    expect(document.body.style.userSelect).toBe("");
  });

  it("侧栏折叠时不渲染把手", () => {
    useUiStore.setState({ sidebarPanelCollapsed: true });
    render(<SidebarResizer />);
    expect(screen.queryByTestId("sidebar-resizer")).toBeNull();
  });
});
