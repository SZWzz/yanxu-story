import { t } from "@app/i18n";
import { projectOptionLabel } from "./project-state";
import type { ProjectSummary, UnclaimedProject } from "@app/services/project-service";

type ProjectGateProps = {
  projects: ProjectSummary[];
  unclaimed: UnclaimedProject[];
  onSelect: (projectId: string) => void;
  onCreate: () => void;
  onClaim: (projectId: string) => void;
};

/**
 * 项目闸门：未就绪时的唯一入口。
 *
 * 结构对应旧版 `index.html:6532-6557` 的 `#story-project-gate`（`aria-live="polite"`），
 * 逐条对齐：标题 / 描述 / **唯一一个**创建入口 / 已有项目下拉 / 未见项目认领按钮。
 * 「只有一个创建入口」是刻意的：旧版这里是 `openStoryProjectCreator()` 的唯一去处，
 * 多出第二个入口就会与旧版的交互路径分叉。
 */
export default function ProjectGate({
  projects,
  unclaimed,
  onSelect,
  onCreate,
  onClaim,
}: ProjectGateProps) {
  return (
    <section
      id="story-project-gate"
      aria-live="polite"
      className="rounded-card border border-line bg-surface p-5"
    >
      <h2 className="text-base font-semibold text-ink">{t("story.project_entry_heading")}</h2>
      <p className="mt-2 text-sm leading-6 text-ink-2">{t("story.project_entry_description")}</p>
      <button
        type="button"
        onClick={onCreate}
        className="mt-4 w-full rounded-control bg-accent px-3 py-2 text-sm font-medium text-white"
      >
        {t("story.create_open_project")}
      </button>

      {projects.length > 0 && (
        <div className="mt-4 border-t border-line pt-4">
          <label htmlFor="story-project-gate-select" className="mb-2 block text-xs font-semibold text-ink-3">
            {t("story.open_project")}
          </label>
          <select
            id="story-project-gate-select"
            // 可访问名与可见 label 取同一个 key（BC-0117）：两处用不同 key 时，
            // 屏幕阅读器读到的与眼睛看到的会不一致。
            aria-label={t("story.open_project")}
            defaultValue=""
            onChange={(event) => onSelect(event.target.value)}
            className="w-full rounded-control border border-line bg-page px-2 py-2 text-sm text-ink"
          >
            <option value="">{t("story.choose_project")}</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {projectOptionLabel(project)}
              </option>
            ))}
          </select>
        </div>
      )}

      {unclaimed.length > 0 && (
        <div className="mt-4 border-t border-line pt-4">
          <div className="text-sm font-semibold text-ink">{t("story.unclaimed_project_title")}</div>
          <p className="mt-1 text-xs leading-5 text-ink-3">{t("story.unclaimed_project_desc")}</p>
          {unclaimed.map((project) => (
            <button
              key={project.id}
              type="button"
              onClick={() => onClaim(project.id)}
              className="mt-2 w-full rounded-control border border-line bg-page px-2 py-2 text-left text-xs text-accent"
            >
              <span className="block">{project.id}</span>
              <span className="mt-1 block text-ink-2">{t("story.unclaimed_project_action")}</span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
