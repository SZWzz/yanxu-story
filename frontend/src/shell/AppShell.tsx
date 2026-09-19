import type { CSSProperties } from "react";
import IconRail from "@app/shell/IconRail";
import SidebarResizer from "@app/shell/SidebarResizer";
import MobileTabs from "@app/shell/MobileTabs";
import FilePanel from "@app/features/workspace/FilePanel";
import WorkspaceMain from "@app/features/workspace/WorkspaceMain";
import { useUiStore } from "@app/state/ui-store";

/**
 * 应用外壳：icon rail + 侧栏 + 主内容区 + 移动端标签栏。
 *
 * 两个必须保留的探针（删掉会静默破坏 next-shell / next-design）：
 * - `data-react-app="true"`：next-shell.spec.mjs 两条用例的唯一定位符；
 * - `data-cjk-sample="true"`：中英混排观感验证点，刻意不带内联 font-family。
 *   `TokenProbe` **不**在这里——它挂在 main.tsx 的根上，见那里的注释。
 *
 * 侧栏宽度的传递方式（**不要改回内联 `width`**）：像素宽度经 CSS 变量 `--sidebar-w`
 * **只在 `md:` 断点消费**。原因是一个会静默失效的 CSS 事实：内联 style 压过一切非
 * `!important` 的类，把 `width` 写成内联会让 `w-4/5 max-w-[300px]`（移动端抽屉）与
 * `md:w-auto` 全部变成死代码——于是一个在桌面上拖到 600px 的宽度会被套到 375px 的手机视口上，
 * 抽屉溢出且不可滚动（根容器是 `overflow-hidden`）。折叠时只把宽度置为 auto 并卸载面板内容；
 * 「零不透明 + 不可点击」在本实现里由卸载 + 移动端自己的类完成，不再有旧版那层 opacity 过渡。
 */
export default function AppShell() {
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const width = useUiStore((state) => state.sidebarWidth);
  const mobileSidebarOpen = useUiStore((state) => state.mobileSidebarOpen);
  const setMobileSidebarOpen = useUiStore((state) => state.setMobileSidebarOpen);

  return (
    <div className="relative flex h-screen overflow-hidden bg-page text-ink">
      <div data-react-app="true" className="flex min-w-0 flex-1">
        <IconRail />

        <div
          data-testid="workspace-sidebar"
          className={
            mobileSidebarOpen
              ? "mobile-sidebar mobile-sidebar-open absolute inset-y-0 left-0 z-40 flex w-4/5 max-w-[300px] flex-col border-r border-line bg-surface md:static md:z-auto md:w-(--sidebar-w) md:min-w-[200px] md:max-w-[600px]"
              : "mobile-sidebar absolute inset-y-0 left-0 z-40 flex w-4/5 max-w-[300px] -translate-x-full flex-col border-r border-line bg-surface md:static md:z-auto md:translate-x-0 md:w-(--sidebar-w) md:min-w-[200px] md:max-w-[600px]"
          }
          style={collapsed ? { width: "auto" } : ({ "--sidebar-w": `${width}px` } as CSSProperties)}
          aria-hidden={collapsed ? "true" : undefined}
        >
          {!collapsed && <FilePanel />}
        </div>

        <SidebarResizer />

        <main id="app-main" className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
          <WorkspaceMain />
        </main>
      </div>

      {mobileSidebarOpen && (
        <div
          className="mobile-overlay fixed inset-0 z-30 bg-black/40 md:hidden"
          aria-hidden="true"
          onClick={() => setMobileSidebarOpen(false)}
        />
      )}
      <MobileTabs />

      {/* 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。 */}
      <p data-cjk-sample="true" className="sr-only">
        汉字渲染检验：他抬起头，看见天边最后一抹余晖正在退去——「要不要走？」她问。
      </p>
    </div>
  );
}
