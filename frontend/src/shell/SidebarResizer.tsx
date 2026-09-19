import { useEffect, useState } from "react";
import { useUiStore } from "@app/state/ui-store";

/**
 * 侧栏宽度拖拽把手（旧版 index.html:8723-8731 + app.js:14107）。
 *
 * 保持旧版语义：mousemove 只在 200–600 之间生效、松手才写 localStorage、
 * 拖拽期间禁止选中页面文字（BC-0098 的验收点）。移动端由父级 `max-md:hidden` 隐藏。
 */
export default function SidebarResizer() {
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const setSidebarWidth = useUiStore((state) => state.setSidebarWidth);
  const commitSidebarWidth = useUiStore((state) => state.commitSidebarWidth);
  const setResizing = useUiStore((state) => state.setResizing);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!dragging) return;
    const onMove = (event: MouseEvent) => setSidebarWidth(event.clientX);
    const onUp = (event: MouseEvent) => {
      commitSidebarWidth(event.clientX);
      setResizing(false);
      setDragging(false);
      document.body.style.userSelect = "";
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [dragging, commitSidebarWidth, setSidebarWidth, setResizing]);

  if (collapsed) return null;

  return (
    <div
      data-testid="sidebar-resizer"
      className="resize-handle w-1 shrink-0 cursor-col-resize max-md:hidden"
      onMouseDown={(event) => {
        event.preventDefault();
        setResizing(true);
        setDragging(true);
        document.body.style.userSelect = "none";
      }}
    />
  );
}
