import { useUiStore } from "@app/state/ui-store";
import { t } from "@app/i18n";
import { Folder, HomeSimple, NavArrowLeft, NavArrowRight } from "@app/design/icons";

/**
 * 左侧图标导航条。
 *
 * 只渲染本切片已迁移的入口（files、logo/回首页、折叠开关）。故事面板入口、设置齿轮、
 * Agent 入口随各自切片加入——**不渲染禁用态占位**：死按钮比缺席更糟。
 *
 * 保留 `data-nav-icon` + `data-icon-role` 相邻属性对与 `data-surface`：它们是
 * icon rail 的既有契约（`ui-repair.spec.mjs` 断言了属性对与三个分组的 surface 名），
 * 也是切换阶段（计划 7）少改一批断言的前提。
 */
export default function IconRail() {
  const activePanel = useUiStore((state) => state.activePanel);
  const collapsed = useUiStore((state) => state.sidebarPanelCollapsed);
  const openSidebarPanel = useUiStore((state) => state.openSidebarPanel);
  const toggleSidebarCollapsed = useUiStore((state) => state.toggleSidebarCollapsed);

  // 与 `max-md:hidden` 对齐：rail 只在 **严格小于** 768px 时隐藏，故 768px 整点上它仍是桌面布局，
  // 点击必须走桌面分支。旧版侧用的是 `max-width: 768px`，这里刻意选不落半像素的那个边界。
  const isMobile = () => window.innerWidth < 768;

  return (
    <nav
      className="icon-rail flex shrink-0 flex-col items-center gap-1 py-2 max-md:hidden"
      data-surface="workspace-navigation"
      role="navigation"
      aria-label={t("sidebar.workspace_navigation")}
    >
      <button
        type="button"
        className="icon-rail-logo"
        aria-label={t("sidebar.go_to_homepage")}
        onClick={() => window.history.pushState({ homepageFolder: "" }, "", "/")}
      >
        <HomeSimple aria-hidden="true" />
      </button>

      <div
        className="icon-rail-group flex flex-col items-center gap-1"
        data-nav-group="files"
        data-surface="resource-navigation"
        role="group"
        aria-label={t("sidebar.nav_files_group")}
      >
        <button
          type="button"
          data-nav-icon="files"
          data-icon-role="file-folder"
          aria-label={t("sidebar.files")}
          aria-current={activePanel === "files" ? "page" : undefined}
          aria-expanded={activePanel === "files" && !collapsed}
          className="icon-rail-btn"
          onClick={() => openSidebarPanel("files", { isMobile: isMobile() })}
        >
          <Folder aria-hidden="true" />
        </button>
      </div>

      <div className="icon-rail-spacer flex-1" />

      <button
        type="button"
        data-nav-icon="panel-toggle"
        data-icon-role="workspace-toggle"
        aria-label={t("sidebar.toggle_sidebar")}
        aria-expanded={!collapsed}
        className="icon-rail-btn hidden md:flex"
        onClick={toggleSidebarCollapsed}
      >
        {collapsed ? <NavArrowRight aria-hidden="true" /> : <NavArrowLeft aria-hidden="true" />}
      </button>
    </nav>
  );
}
