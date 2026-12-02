import type { StoryEntityRow } from '../../../services/story';
import { PROFILE_EDITORS } from '../profile/profileEditorRegistry';

/**
 * 2026-11-23 审计 P3-2：这份 wrapper 原来有 28 行，与另外四份只差文案与读写函数。
 * 现在逻辑全在 `profileEditorRegistry` 的配置表里，这里只保留按 kind 取组件的入口
 * （现有 import 与测试不用改）。
 */
export const OrganizationProfileEditor = PROFILE_EDITORS.organization.component;

export type OrganizationProfileEditorProps = {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
};
