import { useEffect, useState } from "react";
import { t } from "@app/i18n";
import { useUiStore } from "@app/state/ui-store";
import { DEFAULT_PROJECT_ID, projectOptionLabel } from "./project-state";
import { useActiveProjectId, useDeleteProject, useProjects, useSaveProject, useSwitchProject } from "./hooks";

/**
 * 项目块：切换下拉 + 名称/描述表单 + 删除按钮。
 *
 * **落位差异（要进收口记录）**：旧版这个块在上下文抽屉 `#story-context-rail` 里
 * （`index.html:6622-6632`），新版把它放在侧栏面板区。切换阶段由计划 3/4 决定上下文抽屉的
 * 最终形态；此处的稳定契约是**根 id `#project-panel`**——oracle 靠 `#project-panel select`
 * 定位切换入口。
 *
 * 与旧版逐条对齐的三处：
 * - 切换下拉**在已就绪时也必须渲染**（否则没有可用的切换入口）；
 * - 删除按钮在活动项目是 `default` 时 `disabled`，`:title` 提示受保护；
 * - 忙碌期文案走 `common.loading`（旧版 `storyProjectDeleteBusy`）。
 */
export default function ProjectPanel() {
  const { data } = useProjects();
  const { activeId } = useActiveProjectId();
  const switchProject = useSwitchProject();
  const saveProject = useSaveProject();
  const deleteProject = useDeleteProject();
  const askConfirm = useUiStore((state) => state.askConfirm);

  const projects = data?.projects ?? [];
  const active = projects.find((project) => project.id === activeId) ?? null;
  const [draft, setDraft] = useState({ name: "", description: "" });

  // 名称/描述跟随活动项目。旧版在 `loadStoryProjects` / `self.storyProject` 赋值处
  // **显式双写** `storyProjectDraft`（app.js:2536-2539）；新版把「草稿跟随服务端事实」
  // 收敛成一处 effect，避免出现两份可能不同步的副本。
  useEffect(() => {
    setDraft({ name: active?.name ?? "", description: active?.description ?? "" });
  }, [active?.id, active?.name, active?.description]);

  const isDefaultProject = activeId === DEFAULT_PROJECT_ID;

  return (
    <div id="project-panel" className="rounded-card border border-line bg-surface p-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-ink-3">{t("story.project")}</div>

      <select
        aria-label={t("story.open_project")}
        value={activeId}
        onChange={(event) => switchProject.mutate(event.target.value)}
        className="mt-2 w-full rounded-control border border-line bg-page px-2 py-2 text-sm text-ink"
      >
        {projects.map((project) => (
          <option key={project.id} value={project.id}>
            {projectOptionLabel(project)}
          </option>
        ))}
      </select>

      <form
        className="mt-3 space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!activeId) return;
          saveProject.mutate({ projectId: activeId, name: draft.name, description: draft.description });
        }}
      >
        <input
          value={draft.name}
          onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))}
          aria-label={t("story.project_name")}
          placeholder={t("story.project_name")}
          className="w-full rounded-control border border-line bg-page px-2 py-2 text-sm text-ink"
        />
        <textarea
          value={draft.description}
          onChange={(event) => setDraft((current) => ({ ...current, description: event.target.value }))}
          rows={2}
          aria-label={t("story.project_description")}
          placeholder={t("story.project_description")}
          className="w-full resize-y rounded-control border border-line bg-page px-2 py-2 text-sm text-ink"
        />
        <button
          type="submit"
          className="w-full rounded-control bg-accent-light px-3 py-2 text-sm font-medium text-accent"
        >
          {saveProject.isPending ? t("common.saving") : t("story.save_project")}
        </button>
        <button
          type="button"
          disabled={deleteProject.isPending || isDefaultProject}
          title={isDefaultProject ? t("story.default_project_protected") : ""}
          onClick={() => {
            if (!active) return;
            // 旧版 `deleteStoryProject`（app.js:6313-6320）先弹确认框，确认后才发请求。
            // 确认框由 store 的 `confirmModal` 驱动，**唯一实例由 `FilePanel` 渲染**
            // （Task 6 接管了这里原来那个「最小确认框」）：动作必须作为第二个参数交给
            // `askConfirm`，留在本地是错的——框是全局的，它只会执行交给它的那一个动作。
            askConfirm(
              {
                // 标题来自旧版 `deleteStoryProject`（`app.js:6317` 的
                // `title: this.storyLabel('delete_project_title')`）——不是默认的
                // `common.confirm_title`。空了它，用户看到的是「确认」，而不是「删除故事项目」。
                title: t("story.delete_project_title"),
                message: t("story.delete_project_confirm", { name: active.name || active.id, id: active.id }),
                confirmLabel: t("story.delete_project_confirm_button"),
                cancelLabel: t("common.cancel"),
                danger: true,
              },
              () => {
                if (activeId) deleteProject.mutate(activeId);
              },
            );
          }}
          className="w-full rounded-control border border-error px-3 py-2 text-sm font-medium text-error"
        >
          {deleteProject.isPending ? t("common.loading") : t("story.delete_project")}
        </button>
      </form>
    </div>
  );
}
