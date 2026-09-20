import { useUiStore } from "@app/state/ui-store";
import { selectActive, useDocumentSessionStore } from "@app/state/document-session";
import { resolveMobileFilesTabAction } from "@app/shell/mobile-tabs";
import { t } from "@app/i18n";
import { Folder } from "@app/design/icons";

/**
 * 移动端底部标签栏。本切片**部分覆盖**：只渲染 Files 入口与抽屉开关，
 * Search / Tags / 故事地图 / 图谱 / 设置 tab 与各自的结果徽标随各自切片加入，
 * 对应的 `BI-` 行在 `behavior-coverage.md` 里逐条登记为「延迟」，不静默丢弃。
 *
 * `aria-label` 取本地化文案、`aria-current` 必须是字面量 `"page"`——两者都是既有断言
 * （`.mobile-bottom-tab[aria-label="设置"]` 那类选择器）依赖的形态。
 */
export default function MobileTabs() {
  const activePanel = useUiStore((state) => state.activePanel);
  const mobileSidebarOpen = useUiStore((state) => state.mobileSidebarOpen);
  const selectedHomepageFolder = useUiStore((state) => state.selectedHomepageFolder);
  const openSidebarPanel = useUiStore((state) => state.openSidebarPanel);
  const setMobileSidebarOpen = useUiStore((state) => state.setMobileSidebarOpen);
  const goToHomepageFolder = useUiStore((state) => state.goToHomepageFolder);

  /**
   * `currentNote` 取自**文档会话**（`selectActive` 返回 entry 引用，天然稳定）：
   * 旧版这两个字段是 `currentNote` / `currentMedia`（`app.js:15049` 的 `mobileFilesTabClick`）。
   *
   * `currentMedia` 在本切片**恒为空串**：媒体查看器属计划 6，没有任何一条路径会让
   * `currentMedia` 有值，因此这里没有可以接的来源；接一个恒假的来源比留空更危险（它会
   * 让「媒体打开着」这条分支看起来已经实现）。`resolveMobileFilesTabAction` 的
   * `currentMedia` 分支已由它自己的纯函数用例覆盖（`AppShell.test.tsx`），
   * 本切片只是没有产生它的运行期路径。
   */
  const activeDocument = useDocumentSessionStore(selectActive);
  const currentNote = activeDocument?.path ?? "";
  const currentMedia = "";

  const active = mobileSidebarOpen
    ? activePanel === "files"
    : !currentNote && !currentMedia;

  return (
    <nav
      className="mobile-bottom-tabs fixed inset-x-0 bottom-0 z-40 flex md:hidden"
      role="navigation"
      aria-label={t("sidebar.workspace_navigation")}
    >
      <button
        type="button"
        className="mobile-bottom-tab flex-1"
        aria-label={t("sidebar.files")}
        aria-current={active ? "page" : undefined}
        onClick={() => {
          const action = resolveMobileFilesTabAction({
            currentNote,
            currentMedia,
            selectedHomepageFolder,
            mobileSidebarOpen,
          });
          if (action.kind === "openHomepageFolder") {
            // 旧版这一支调的是 `goToHomepageFolder(parentFolder)`（`app.js:15058-15063`），
            // 因此要连着做三件事，少了任何一件这条分支都是半截的：
            // 1. **关掉当前文档**——本切片的主内容区按「有没有打开文档」二选一渲染，
            //    不关文档时点了标签栏页面**什么都不变**（移动端唯一的退出正文入口失效）；
            // 2. 换当前目录（不是项目根：根靠面包屑一步可达，位置丢了不可恢复）；
            // 3. `pushState` 回 `/`，否则地址栏还指着那篇笔记，刷新会把它重新打开。
            // 与 `WorkspaceMain.openHomepageFolder` 是同一条规则的第二个调用点
            // （两处都只有三行；抽公共模块需要动本任务范围外的文件）。
            useDocumentSessionStore.getState().close();
            goToHomepageFolder(action.folder);
            window.history.pushState({ homepageFolder: action.folder || "" }, "", "/");
            setMobileSidebarOpen(false);
            return;
          }
          openSidebarPanel("files", { isMobile: true });
          setMobileSidebarOpen(!mobileSidebarOpen);
        }}
      >
        <Folder aria-hidden="true" />
      </button>
    </nav>
  );
}
