import { lazy } from 'react';

import type { AgentContextPreview, AgentContextSuggestionKind, AgentWorkflow } from '../../services/agent';
import type { ImportItemResult } from '../../services/documents';
import type { GuideBlueprintTarget } from '../creation-guidance/service';
import { storyRelationTypeLabel } from '../story/storyLabels';
import { AGENT_WORKFLOW_PRESETS } from './workflowPresets';

export const LazyModelPickerDialog = lazy(() => import('./ModelPickerDialog').then(({ ModelPickerDialog }) => ({
  default: ModelPickerDialog,
})));
export const LazyReferenceProgressControls = lazy(() => import('./ReferenceProgressControls').then(({ ReferenceProgressControls }) => ({
  default: ReferenceProgressControls,
})));

export type ReferencePreviewState = {
  key: string;
  status: 'preparing' | 'ready' | 'failed' | 'canceled' | 'unauthorized' | 'refused';
  preview?: AgentContextPreview;
  detail?: string;
};

export const NOOP_OPEN_DOCUMENT = (_path: string) => {};
export const NOOP_SESSION_CREATED = (_sessionId: string) => {};
let importBatchSequence = 0;
export function nextImportBatchId() {
  importBatchSequence += 1;
  return `import-${Date.now().toString(36)}-${importBatchSequence.toString(36)}`;
}

export function newContextCompressionId() {
  const random = globalThis.crypto;
  return `compress-${random && typeof random.randomUUID === 'function'
    ? random.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`}`;
}

export const IMPORT_STATUS_LABELS: Record<ImportItemResult['status'], string> = {
  imported: '已导入',
  skipped: '已跳过',
  conflict: '名称冲突',
  rejected: '未导入',
};

export type ComposerImportFeedback = ImportItemResult | {
  path: string;
  status: 'unknown';
  error_code?: string;
};

export const MAX_SELECTED_SKILLS = 8;
export const NON_SKILL_SLASH_PREFIX = /^(?:compact|compress|summarize|settings?|model|config|provider|effort|thinking|reasoning|think|plan|goal|objective|plain|chat|default|draft|write|continue|review|audit|check|continuity|revise|canon|lore|complete|rewrite|edit|selection|guide|start|new|onboarding|target|pov|perspective|view|author|character|视角|目标|设置|压缩|思考|普通回答|按蓝图|审校|补全|局部重写|新作品)/iu;
export const NON_POV_SLASH_PREFIX = /^(?:compact|compress|summarize|settings?|model|config|provider|effort|thinking|reasoning|think|plan|goal|objective|plain|chat|default|draft|write|continue|review|audit|check|continuity|revise|canon|lore|complete|rewrite|edit|selection|guide|start|new|onboarding|target|skill|skills|技能|目标|设置|压缩|思考|普通回答|按蓝图|审校|补全|局部重写|新作品)/iu;

export const CONTEXT_KIND_LABELS: Record<AgentContextSuggestionKind, string> = {
  document: '文档',
  chapter: '章节',
  character: '角色',
  world: '世界',
  world_rule: '世界规则',
  place: '地点',
  entity: '项目资料',
  blueprint: '蓝图',
};

export const CONTEXT_KIND_KEYWORDS: Record<AgentContextSuggestionKind, readonly string[]> = {
  document: ['doc', 'document', 'note', 'file'],
  chapter: ['chapter', 'ch'],
  character: ['char', 'character', 'person'],
  world: ['world', 'lore'],
  world_rule: ['rule', 'world_rule', 'setting'],
  place: ['place', 'location'],
  entity: ['entity', 'item', 'org', 'faction', 'term', 'fact'],
  blueprint: ['blueprint', 'outline'],
};

export type ComposerTarget = {
  kind: 'chapter' | 'document';
  id: string;
  label: string;
};

export type ReferencePanelPosition = {
  left: number;
  top: number;
  width: number;
  maxHeight: number;
};

export const REFERENCE_PANEL_EDGE = 8;
export const REFERENCE_PANEL_GAP = 8;
export const REFERENCE_PANEL_WIDTH = 360;
export const REFERENCE_PANEL_MAX_HEIGHT = 560;

/** Existing slash-menu tasks plus the guided tasks shared with the home screen. */
export const WORKFLOWS: ReadonlyArray<{
  key: string;
  id: AgentWorkflow;
  label: string;
  hint: string;
  keywords: readonly string[];
  commandHint: string;
  needsSelection?: boolean;
}> = [
  { key: 'plain', id: '', label: '普通回答', hint: '不绑定目标；成果可以读、精修，或改绑到一份文档后整篇写入', keywords: ['plain', 'chat', 'default'], commandHint: '/plain' },
  ...AGENT_WORKFLOW_PRESETS.map((preset) => ({
    key: preset.id,
    id: preset.id,
    label: preset.title,
    hint: preset.hint,
    keywords: preset.id === 'continue_chapter'
      ? ['draft', 'write', 'continue', 'chapter']
      : preset.id === 'continuity_check'
        ? ['review', 'audit', 'check', 'continuity', 'revise']
        : ['canon', 'world', 'lore', 'complete'],
    commandHint: preset.id === 'continue_chapter'
      ? '/draft'
      : preset.id === 'continuity_check'
        ? '/review'
        : '/canon',
  })),
  {
    key: 'rewrite_selection',
    id: 'rewrite_selection',
    label: '局部重写',
    hint: '只替换你引用的那一段；先在文稿里选中一段',
    keywords: ['rewrite', 'edit', 'selection'],
    commandHint: '/rewrite',
    needsSelection: true,
  },
];

export function contextSourceLabel(
  row: Pick<AgentContextPreview['manifest'][number], 'type' | 'label' | 'excerpt'>,
): string {
  const label = row.label.trim() || '未命名资料';
  if (row.type !== 'relationship' || !row.label.trim() || !row.excerpt) return label;

  // Relationship excerpts are generated as “source name + relation ID + target name”.
  // Keep that concise index shape instead of exposing the excerpt/body in the UI.
  const relationSeparator = ` ${row.label} `;
  const relationIndex = row.excerpt.indexOf(relationSeparator);
  if (relationIndex <= 0) return label;

  const sourceName = row.excerpt.slice(0, relationIndex).trim();
  const targetName = row.excerpt.slice(relationIndex + relationSeparator.length).trim();
  if (!sourceName || !targetName) return label;

  const localizedRelation = storyRelationTypeLabel(row.label);
  const relationLabel = localizedRelation === '其他关系' ? row.label : localizedRelation;
  return `${sourceName} → ${targetName} · ${relationLabel}`;
}

export type ComposerProps = {
  projectId: string;
  sessionId: string | null;
  /** 未配置模型时打开连接设置；已配置时可从当前服务商清单中选择模型。 */
  onOpenSettings: () => void;
  onOpenDocument?: (path: string) => void;
  /** 打开本章蓝图（B13）：由 shell 切到蓝图面并带上这一章的作用域。 */
  onOpenBlueprint?: (chapterId: string) => void;
  onOpenGuideBlueprint?: (target: GuideBlueprintTarget) => void;
  onOpenGuideMaterials?: () => void;
  onSessionCreated?: (sessionId: string) => void;
  /**
   * 作者此刻在蓝图面看的那一章（B10）：与这条任务绑定的章不同时，先把选择摆出来，
   * 不把要求惄惄发给另一章。
   */
  browsedChapterId?: string | null;
  /** 切到另一条任务（不一致时「切到本章任务」用的就是它）。 */
  onSelectTask?: (sessionId: string) => void;
  onBeforeSubmit?: () => boolean;
  /** Open the session goal panel; `/goal` is the explicit goal-mode entry. */
  onOpenGoal?: () => void;
};
