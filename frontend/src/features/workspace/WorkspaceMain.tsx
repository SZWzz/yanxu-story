import { t } from "@app/i18n";

/**
 * 主内容区的派发点。Task 2 只到「闸门占位」；项目闸门本体在 Task 3、
 * 文档编辑面在 Task 7、首页网格在 Task 8 接进来。
 */
export default function WorkspaceMain() {
  return (
    <div id="main-content-area" role="status" className="rounded-card border border-line p-6">
      <p className="text-sm text-ink-2">{t("story.project_required")}</p>
    </div>
  );
}
