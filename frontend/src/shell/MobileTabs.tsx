import { useUiStore } from "@app/state/ui-store";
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

  // currentNote / currentMedia 来自 Task 7 的会话 store；本任务先接一个恒空的占位来源，
  // Task 7 替换为真实选择器（那时本节的行为测试会补上正文场景）。
  const currentNote = "";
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
            goToHomepageFolder(action.folder);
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
