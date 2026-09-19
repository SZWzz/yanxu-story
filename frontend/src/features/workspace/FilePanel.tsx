import { t } from "@app/i18n";

/**
 * 文件面板外壳。Task 2 只建外壳；树、收藏区、工具条、拖拽区在 Task 5 填入。
 * 三个 id/class 从第一天起就是契约（`ui-repair.spec.mjs:415-440`），不要改名。
 */
export default function FilePanel() {
  return (
    <div id="sidebar-file-panel" className="sidebar-file-panel flex h-full flex-col">
      <div id="sidebar-files-header" className="sidebar-files-header flex items-center justify-between px-3 py-2">
        <span>{t("sidebar.files")}</span>
      </div>
      <div id="sidebar-project-tree" className="sidebar-project-tree flex-1 overflow-y-auto p-2">
        <p className="text-xs text-ink-3">{t("sidebar.loading_notes")}</p>
      </div>
    </div>
  );
}
