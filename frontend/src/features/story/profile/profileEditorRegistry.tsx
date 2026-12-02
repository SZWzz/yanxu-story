import type { ComponentType } from 'react';

import type { StoryEntityRow } from '../../../services/story';
import { fetchFactionProfile, patchFactionProfile } from '../../../services/storyFactionProfile';
import { fetchObjectProfile, patchObjectProfile } from '../../../services/storyObjectProfile';
import { fetchOrganizationProfile, patchOrganizationProfile } from '../../../services/storyOrganizationProfile';
import { fetchPlaceProfile, patchPlaceProfile } from '../../../services/storyPlaceProfile';
import { fetchWorldProfile, patchWorldProfile } from '../../../services/storyWorldProfile';
import { StructuredProfileEditor } from './StructuredProfileEditor';
import { FACTION_PROFILE_FIELDS } from '../faction-profile/factionProfileFields';
import { OBJECT_PROFILE_FIELDS } from '../object-profile/objectProfileFields';
import { ORGANIZATION_PROFILE_FIELDS } from '../organization-profile/organizationProfileFields';
import { PLACE_PROFILE_FIELDS } from '../place-profile/placeProfileFields';
import { WORLD_PROFILE_FIELDS } from '../world-profile/worldProfileFields';

/**
 * 结构化档案编辑器的配置表（2026-11-23 审计 P3-2）。
 *
 * 原来 `faction` / `object` / `organization` / `place` / `world` 各有一份 28 行的
 * wrapper，五份只差 `title` / `description` / `fields` / `fetch` / `patch` ——
 * 逻辑全在 `StructuredProfileEditor` 里。这里收成一张表，wrapper 变成一行。
 *
 * **刻意不并进来的两类**：
 * - `character`（人物）有 POV、认知与关系摘要等额外交互；
 * - `term`（术语）有使用范围与相关资料联动。
 * 把它们塞进通用表只会让表里长出一堆 `if (kind === ...)`。
 */

export interface ProfileEditorProps {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}

export interface ProfileEditorEntry {
  /** 卡片标题，也是保存按钮文案的前缀。 */
  title: string;
  /** 一句话说明这块该写什么、什么该去关系里维护。 */
  description: string;
  saveLabel: string;
  fields: readonly { id: string; label: string; maxLength: number; placeholder: string }[];
  /**
   * 各 profile 的读写函数签名只差字段类型，而 `StructuredProfileEditor` 是泛型的。
   * 这里用「任意入参、任意返回」的擦除签名：类型安全由各 service 自己的
   * `fetchXxxProfile` / `patchXxxProfile` 保证，配置表只负责把它们接起来。
   */
  fetchProfile: (...args: never[]) => Promise<unknown>;
  patchProfile: (...args: never[]) => Promise<unknown>;
  /** 由配置表生成的组件；调用方直接渲染它。 */
  component: ComponentType<ProfileEditorProps>;
}

type ProfileEditorConfig = Omit<ProfileEditorEntry, 'component'>;

const CONFIG: Record<string, ProfileEditorConfig> = {
  faction: {
    title: '势力档案',
    description: '描述势力的立场、目标、影响范围和行动方式；盟友、对手与成员以资料关系维护。',
    saveLabel: '保存势力档案',
    fields: FACTION_PROFILE_FIELDS,
    fetchProfile: fetchFactionProfile,
    patchProfile: patchFactionProfile,
  },
  object: {
    title: '物件档案',
    description: '描述类别、外观、用途与限制；持有、转移、损坏和出现位置以关系、事件及证据维护。',
    saveLabel: '保存物件档案',
    fields: OBJECT_PROFILE_FIELDS,
    fetchProfile: fetchObjectProfile,
    patchProfile: patchObjectProfile,
  },
  organization: {
    title: '组织档案',
    description: '记录组织的宗旨、正式结构与运作方式；成员、总部和隶属关系由资料关系维护。',
    saveLabel: '保存组织档案',
    fields: ORGANIZATION_PROFILE_FIELDS,
    fetchProfile: fetchOrganizationProfile,
    patchProfile: patchOrganizationProfile,
  },
  place: {
    title: '地点档案',
    description: '描述环境、特征与进入限制；所属世界和上下级地点以资料关系维护。',
    saveLabel: '保存地点档案',
    fields: PLACE_PROFILE_FIELDS,
    fetchProfile: fetchPlaceProfile,
    patchProfile: patchPlaceProfile,
  },
  world: {
    title: '世界资料',
    description: '补充世界整体的时代、地理与社会背景；具体规则由世界规则资料分别维护。',
    saveLabel: '保存世界资料',
    fields: WORLD_PROFILE_FIELDS,
    fetchProfile: fetchWorldProfile,
    patchProfile: patchWorldProfile,
  },
};

function buildEditor(config: ProfileEditorConfig): ComponentType<ProfileEditorProps> {
  return function ProfileEditor({ projectId, entity, onEntityReloaded }: ProfileEditorProps) {
    return (
      <StructuredProfileEditor
        projectId={projectId}
        entity={entity}
        title={config.title}
        description={config.description}
        saveLabel={config.saveLabel}
        fields={config.fields as never}
        fetchProfile={config.fetchProfile as never}
        patchProfile={config.patchProfile as never}
        onEntityReloaded={onEntityReloaded}
      />
    );
  };
}

export const PROFILE_EDITORS: Record<string, ProfileEditorEntry> = Object.fromEntries(
  Object.entries(CONFIG).map(([kind, config]) => [kind, { ...config, component: buildEditor(config) }]),
);

/** 按资料 kind 取编辑器；`character` / `term` 与未知类型返回 `null`（调用方自己处理）。 */
export function profileEditorFor(kind: string): ProfileEditorEntry | null {
  return PROFILE_EDITORS[kind] ?? null;
}
