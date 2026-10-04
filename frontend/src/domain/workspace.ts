import type { AppConfig } from '../services/config';

/** The author-facing surface shown in the centre pane. */
export type WorkspaceSection = 'task' | 'story' | 'graph' | 'blueprint' | 'delivery';

export interface WorkspaceStatus {
  label: string;
  /** Anything the author must be able to read as text, not just as a colour. */
  detail: string;
}

export function workspaceStatus(config: AppConfig): WorkspaceStatus {
  if (!config.story.projectId) {
    return { label: '未绑定项目', detail: '当前没有可写入的项目，先创建或打开一个项目。' };
  }
  if (config.demoMode) {
    return { label: '演示模式', detail: '请求受限，产出不会写入你的项目。' };
  }
  return { label: `项目 ${config.story.projectId}`, detail: `状态库 schema v${config.story.schemaVersion}` };
}

export function displayName(config: AppConfig, fallback: string): string {
  return config.name.trim() === '' ? fallback : config.name;
}
