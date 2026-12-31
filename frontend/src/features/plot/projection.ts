import { newOperationId } from '../../lib/operationId';
import { readStorageJson } from '../../lib/storage';
import type { BranchSandboxOption, ChapterBlueprintContent, BlueprintSceneBeat } from '../blueprint/types';
import { routeScenes } from './editor';
import type { PlotContent, PlotNode } from './types';

type PlotBlueprint = Pick<ChapterBlueprintContent, 'scene_beats' | 'outline'>
  & Partial<Pick<ChapterBlueprintContent, 'direction' | 'title'>>;

export function fromBlueprint(blueprint: PlotBlueprint): PlotContent {
  const nodes: PlotNode[] = blueprint.scene_beats?.length
    ? blueprint.scene_beats.map(beat => ({
      id: newOperationId(), title: beat.title, source_beat_id: beat.id,
      kind: beat.beat_kind === 'scene' ? '' : beat.beat_kind,
      action: beat.action, outcome: beat.outcome, emotion: beat.emotion,
      subtext: beat.subtext, actor_ids: beat.active_entity_id ? [beat.active_entity_id] : [],
    }))
    : blueprint.outline.map(beat => ({ id: newOperationId(), title: beat.text, source_beat_id: beat.id }));
  const direction = blueprint.direction;
  if (!nodes.length && direction?.trim()) {
    // A free-form direction may be much longer than a plot field. The full
    // text lives in the chapter source snapshot even for a long passage.
    nodes.push({
      id: newOperationId(), title: blueprint.title?.trim() || '本章走向',
      ...(Array.from(direction).length <= 4096
        ? { action: direction }
        : { notes: '这段走向较长，完整原文在「更多」的「蓝图来源」里。可以先写这一场。' }),
    });
  }
  const id = newOperationId();
  return { nodes, edges: [], selected_route_id: id, routes: [{ id, title: '主线', node_ids: nodes.map(n => n.id) }] };
}

export function toSceneBeats(doc: PlotContent, original: BlueprintSceneBeat[] = []): BlueprintSceneBeat[] {
  const scenes = routeScenes(doc);
  if (!scenes.length || scenes.length > 16) throw new Error('一次可以带回 1 至 16 场，请先调整当前路线。');
  const used = new Set<string>();
  return scenes.map(scene => {
    const source = original.find(beat => beat.id === scene.source_beat_id);
    const id = scene.source_beat_id && !used.has(scene.source_beat_id) ? scene.source_beat_id : newOperationId();
    used.add(id);
    return {
      ...source, id, title: scene.title, subtext: scene.subtext ?? '',
      active_entity_id: scene.actor_ids?.[0] ?? null,
      beat_kind: scene.kind?.trim() || 'scene',
      action: scene.action ?? source?.action,
      outcome: scene.outcome ?? source?.outcome,
      emotion: scene.emotion ?? source?.emotion,
    };
  });
}

/** Temporary reading identities never become graph ids. Only the service can import a sandbox. */
export function branchScenes(option: Pick<BranchSandboxOption, 'id' | 'suggested_beats'>): PlotNode[] {
  return (option.suggested_beats ?? []).map((beat, i) => ({
    id: 'idea:' + option.id + ':' + i, title: beat.title, action: beat.action, outcome: beat.outcome,
    kind: beat.beat_kind, emotion: beat.emotion, subtext: beat.subtext,
    actor_ids: beat.active_entity_id ? [beat.active_entity_id] : [],
  }));
}

export function layoutPositions(key: string): Record<string, { x: number; y: number }> {
  const rows = readStorageJson<Record<string, { x: number; y: number }>>(key);
  return Object.fromEntries(Object.entries(rows ?? {}).flatMap(([id, point]) =>
    Number.isFinite(point?.x) && Number.isFinite(point?.y) ? [[id, { x: point.x, y: point.y }]] : []
  ));
}

export const edgeLabels = { cause: '导致', echo: '铺垫／回收', contrast: '对照' };
export const fieldLabels = {
  title: '场景标题', kind: '场景类型', time_anchor: '故事时点', location: '地点', goal: '目标',
  obstacle: '阻力', action: '行动', outcome: '结果', knowledge_delta: '认知变化', emotion: '情绪',
  subtext: '潜台词', notes: '备注与转场', actor_ids: '出场人物', thread_id: '故事线',
  locked: '锁定', source_beat_id: '来源节拍', intentional_jump: '有意跳跃',
};
