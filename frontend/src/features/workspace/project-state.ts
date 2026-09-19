import type { ProjectSummary, UnclaimedProject } from "@app/services/project-service";

export const DEFAULT_PROJECT_ID = "default";
/** 与旧版 `#story-project-setup-id` 的 pattern 属性逐字一致。 */
export const PROJECT_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
/**
 * 同一个规则的**属性**形态，供 `<input pattern>` 使用（HTML 的 pattern 隐式锚定，故不带 `^ $`）。
 * 与 `PROJECT_ID_PATTERN` 是同一条规则的两处表达，改一处必须改另一处——
 * 分开写是因为 pattern 属性必须逐字等于旧版 `index.html:5427` 上的字符串。
 */
export const PROJECT_ID_PATTERN_ATTRIBUTE = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}";

/**
 * 活动项目的选择规则（旧版 `loadStoryProjects` app.js:2512-2543 逐条对齐）：
 * 已存 id → 默认 id → 列表第一个 → null。
 * 注意 `default` 只是 API 兼容 id，不是可见的首个项目：它不在列表里就不能被选中。
 */
export function resolveActiveProjectId(input: {
  projects: ProjectSummary[];
  storedId: string;
  defaultId?: string;
}): string | null {
  const defaultId = input.defaultId ?? DEFAULT_PROJECT_ID;
  const ids = input.projects.map((project) => project.id);
  if (input.storedId && ids.includes(input.storedId)) return input.storedId;
  if (ids.includes(defaultId)) return defaultId;
  return ids[0] ?? null;
}

/** 旧版 `storyProjectReady()` 的等价判定：id 非空且确实在项目列表中。 */
export function isProjectReady(input: { activeId: string; projects: ProjectSummary[] }): boolean {
  if (!input.activeId) return false;
  return input.projects.some((project) => project.id === input.activeId);
}

export function projectOptionLabel(project: ProjectSummary): string {
  return `${project.name} · ${project.id}`;
}

export function validateProjectDraft(draft: { project_id: string; name: string; description?: string }):
  | { valid: true; errors: Record<string, never> }
  | { valid: false; errors: { project_id?: string; name?: string } } {
  const errors: { project_id?: string; name?: string } = {};
  if (!PROJECT_ID_PATTERN.test(draft.project_id.trim())) errors.project_id = "invalid_project_id";
  if (!draft.name.trim()) errors.name = "required_project_name";
  if (Object.keys(errors).length > 0) return { valid: false, errors };
  return { valid: true, errors: {} };
}

export type { ProjectSummary, UnclaimedProject };
