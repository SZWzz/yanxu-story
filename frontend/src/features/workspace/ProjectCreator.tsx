import { useState } from "react";
import { t } from "@app/i18n";
import { PROJECT_ID_PATTERN_ATTRIBUTE, validateProjectDraft } from "./project-state";

export type ProjectDraft = { project_id: string; name: string; description: string };

type ProjectCreatorProps = {
  /** create = 新建项目；claim = 认领旧版遗留的故事数据（id 由后端给定，只读）。 */
  mode: "create" | "claim";
  projectId?: string;
  onSubmit: (draft: ProjectDraft) => void;
  onCancel: () => void;
};

/**
 * 项目创建器 / 认领表单。
 *
 * 字段 id、`pattern`、`readonly`、placeholder 与 aria-label 全部逐字对齐旧版
 * `index.html:5426-5436`：三个字段各有 `<label for>` 与 `aria-label`（BC-0117），
 * id 字段受 `pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}"` 约束。
 *
 * 校验**必须**走 `validateProjectDraft`（与旧版 `#story-project-setup-id` 的 pattern 同源），
 * 失败只走 `role="alert"` 错误槽、**不发请求**——先提交再由后端拒绝会多出一条 oracle 可见的
 * 失败请求，而旧版根本不发。
 */
export default function ProjectCreator({
  mode,
  projectId = "",
  onSubmit,
  onCancel,
}: ProjectCreatorProps) {
  const [draft, setDraft] = useState<ProjectDraft>({
    project_id: projectId,
    name: "",
    description: "",
  });
  // 存的是**文案**而不是错误码：错误槽是给作者看的，渲染时再翻译会让「t() 在外层」变成
  // 「t() 在渲染时」，两者对可访问名没有区别，但存文案让断言能看到真实字符串。
  const [error, setError] = useState("");

  const isClaim = mode === "claim";
  const update = (field: keyof ProjectDraft) => (
    event: { target: { value: string } },
  ) => setDraft((current) => ({ ...current, [field]: event.target.value }));

  const handleSubmit = (event: { preventDefault: () => void }) => {
    event.preventDefault();
    const trimmed: ProjectDraft = {
      project_id: draft.project_id.trim(),
      name: draft.name.trim(),
      description: draft.description.trim(),
    };
    // 认领模式**不校验 id 的 pattern**：id 由服务端/URL 决定，输入框是 `readonly`，用户改不了。
    // 旧版 `claimStoryProject`（app.js:2810-2816）同样只看 `claimId && draft.name.trim()`；
    // 而 HTML 的 `pattern` 对 readonly 输入根本不参与约束校验，所以它在这里从来没生效过。
    // 若照搬创建模式那套校验，目录名不是 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` 的隐式项目
    // （例如中文目录名）会**永远认领不了**，而用户没有任何办法改 id——一个卡死人的缺陷。
    if (isClaim) {
      if (!trimmed.name) {
        setError(t("story.required_project_id_name"));
        return;
      }
      setError("");
      onSubmit(trimmed);
      return;
    }

    const result = validateProjectDraft(trimmed);
    if (!result.valid) {
      setError(
        [
          result.errors.project_id ? t("story.project_id_help") : "",
          result.errors.name ? t("story.required_project_id_name") : "",
        ]
          .filter(Boolean)
          .join(" "),
      );
      return;
    }
    setError("");
    onSubmit(trimmed);
  };

  return (
    <form onSubmit={handleSubmit} className="rounded-card border border-line bg-surface p-5">
      <h2 className="text-base font-semibold text-ink">{t("story.project_entry_heading")}</h2>
      <p className="mt-2 text-sm leading-6 text-ink-2">{t("story.project_entry_description")}</p>

      <div className="mt-4">
        <label htmlFor="story-project-setup-id" className="mb-1 block text-sm font-medium text-ink">
          {t("story.project_id")}
        </label>
        <input
          id="story-project-setup-id"
          value={draft.project_id}
          onChange={update("project_id")}
          required
          pattern={PROJECT_ID_PATTERN_ATTRIBUTE}
          readOnly={isClaim}
          aria-label={t("story.project_id")}
          placeholder={t("story.project_id_hint")}
          className="w-full rounded-control border border-line bg-page px-3 py-2 text-sm text-ink"
        />
        <p className="mt-1 text-xs text-ink-3">{t("story.project_id_help")}</p>
      </div>

      <div className="mt-4">
        <label htmlFor="story-project-setup-name" className="mb-1 block text-sm font-medium text-ink">
          {t("story.new_project_name")}
        </label>
        <input
          id="story-project-setup-name"
          value={draft.name}
          onChange={update("name")}
          required
          aria-label={t("story.new_project_name")}
          placeholder={t("story.project_name_hint")}
          className="w-full rounded-control border border-line bg-page px-3 py-2 text-sm text-ink"
        />
      </div>

      <div className="mt-4">
        <label
          htmlFor="story-project-setup-description"
          className="mb-1 block text-sm font-medium text-ink"
        >
          {t("story.description_optional")}
        </label>
        <textarea
          id="story-project-setup-description"
          value={draft.description}
          onChange={update("description")}
          rows={3}
          aria-label={t("story.description_optional")}
          placeholder={t("story.project_description_hint")}
          className="w-full resize-y rounded-control border border-line bg-page px-3 py-2 text-sm text-ink"
        />
      </div>

      {/* 错误槽只在校验失败时出现；`role="alert"` 让它在屏幕上被读出来。 */}
      {error ? (
        <div role="alert" className="mt-4 rounded-control border border-error px-3 py-2 text-sm text-error">
          {error}
        </div>
      ) : null}

      <div className="mt-4 flex gap-2">
        <button
          type="submit"
          className="rounded-control bg-accent px-3 py-2 text-sm font-medium text-white"
        >
          {isClaim ? t("story.claim_open_project") : t("story.create_open_project")}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-control border border-line px-3 py-2 text-sm text-ink-2"
        >
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}
