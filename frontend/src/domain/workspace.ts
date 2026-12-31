import type { AppConfig } from '../services/config';

/** The author-facing surface shown in the centre pane. */
export type WorkspaceSection =
  | 'task'
  | 'agents'
  | 'stage'
  | 'story'
  | 'graph'
  | 'blueprint'
  | 'plot'
  | 'delivery'
  | `plugin:${string}:${string}`;

/** A plugin-contributed page, addressed as `plugin:<plugin id>:<page id>`. */
export function isPluginSection(section: WorkspaceSection): section is `plugin:${string}:${string}` {
  return section.startsWith('plugin:');
}

export function pluginSection(pluginId: string, pageId: string): WorkspaceSection {
  return `plugin:${pluginId}:${pageId}`;
}

/**
 * 工作面的作者语言名字（2026-11-23 审计 P3-3）。
 *
 * 与侧栏 `SidebarNav` 的文案同源 —— 标签页标题、侧栏、面包屑说的是同一个词。
 * `task` 是默认面，标题里不重复写「任务」。
 */
export const WORKSPACE_SECTION_LABELS: Record<string, string> = {
  task: '任务',
  agents: '智能体',
  stage: '推演剧场',
  story: '故事资料',
  graph: '图谱',
  blueprint: '蓝图',
  plot: '剧情图',
  delivery: '交付',
};

export interface WorkspaceStatus {
  label: string;
  /** Anything the author must be able to read as text, not just as a colour. */
  detail: string;
}

export function workspaceStatus(config: AppConfig): WorkspaceStatus {
  if (!config.story.projectId) {
    return { label: '尚未选择项目', detail: '请先创建或打开一个项目。' };
  }
  if (config.demoMode) {
    return { label: '演示模式', detail: '部分功能不可用，试用内容不会保存到你的项目。' };
  }
  return { label: `项目 ${config.story.projectId}`, detail: '文稿和故事资料将保存在这个项目中。' };
}

export function displayName(config: AppConfig, fallback: string): string {
  return config.name.trim() === '' ? fallback : config.name;
}
