/**
 * 图谱的视觉词汇：三类边、五类资料、两种结构节点。
 *
 * 存在的理由和 `story-graph.css` 那条一样 —— 画布上现在有三类连接（关系 / 事实 /
 * 故事线）和八种资料类别，全靠同一种白胶囊 + 灰点 + 同色实线是分不出来的。作者看
 * 图谱是为了回答"谁和谁有关"，不是看一片同样的点。
 *
 * 颜色一律走 `design/globals.css` 的语义色板（accent / green / orange / ink），
 * 不在这里写十六进制；`token-guard` 守的是类名，这里返回的也是类名。
 */

export type EdgeFamily = 'relationship' | 'fact' | 'thread' | 'chapter';

const EDGE_FAMILY_LABELS: Record<EdgeFamily, string> = {
  relationship: '关系',
  fact: '事实',
  thread: '故事线',
  chapter: '章节',
};

/** 三类连接各自的样子。虚线只留给"事实"和"身份未披露"，两者靠间隔区分。 */
export function edgeFamilyLabel(family: EdgeFamily): string {
  return EDGE_FAMILY_LABELS[family];
}

export function normalizeFamily(value: string | undefined): EdgeFamily {
  return value === 'fact' || value === 'thread' || value === 'chapter' ? value : 'relationship';
}

/**
 * 一条边的视觉。`withheld` 是"另一端身份未披露"，它压过类别的样子 ——
 * 但必须仍然看得出类别，所以只换线型不换颜色。
 */
export function edgeVisual(
  family: EdgeFamily,
  options: { highlighted: boolean; withheld: boolean; muted: boolean },
): { stroke: string; strokeWidth: number; strokeDasharray?: string; opacity: number } {
  const stroke = family === 'thread'
    ? 'var(--story-graph-thread)'
    : family === 'fact'
      ? 'var(--story-graph-fact)'
      : 'var(--story-graph-edge)';
  const width = family === 'thread' ? 1.7 : family === 'fact' ? 1 : family === 'chapter' ? 1 : 1.25;
  const dash = options.withheld ? '6 4' : family === 'fact' ? '3 3' : undefined;
  return {
    stroke: options.highlighted ? 'var(--accent)' : stroke,
    strokeWidth: options.highlighted ? width + 0.4 : width,
    strokeDasharray: dash,
    // 章节边是结构线，比关系更淡：它说的是"这一章写了谁"，不是"谁和谁有私交"。
    opacity: options.muted ? 0.12 : dash ? 0.85 : family === 'chapter' ? 0.75 : 1,
  };
}

/**
 * 边上的字。故事线边在投影里没有 label（`type: 'thread'`），不兜住就会把英文
 * `thread` 直接画到画布和清单上；事实边的 label 是谓词，直接用。
 */
export function edgeLabel(
  edge: { family?: string; type?: string; label?: string },
  relationLabels: Record<string, string>,
): string {
  const family = normalizeFamily(edge.family);
  if (family === 'chapter') return edge.label || EDGE_FAMILY_LABELS.chapter;
  if (family === 'thread') return EDGE_FAMILY_LABELS.thread;
  if (family === 'fact') return edge.label || EDGE_FAMILY_LABELS.fact;
  const type = String(edge.type ?? '');
  return relationLabels[type] ?? edge.label ?? type ?? EDGE_FAMILY_LABELS.relationship;
}

/**
 * 资料类别 → 标记的**颜色 + 形状**（2026-12-14）。
 *
 * 以前只有颜色：色觉障碍的作者在画布上分不出人物/地点/组织。形状是第二通道，
 * 图例与工具栏的类别筛选也复用同一个标记。五桶：圆(人物) / 方(地点) / 菱形(组织) /
 * 环(物件术语) / 横条(世界观)。
 */
export function entityKindGlyphClass(kind: string | undefined): string {
  switch (kind) {
    case 'character':
      return 'size-1.5 rounded-full bg-accent';
    case 'place':
    case 'location':
      return 'size-1.5 rounded-none bg-green';
    case 'organization':
    case 'faction':
      return 'size-1.5 rotate-45 rounded-none bg-orange';
    case 'object':
    case 'item':
    case 'term':
      return 'size-1.5 rounded-full border border-ink-3 bg-transparent';
    case 'world':
    case 'worldview':
    case 'world_rule':
      return 'h-1 w-2.5 rounded-full bg-ink';
    default:
      return 'size-1.5 rounded-full bg-ink-2';
  }
}

/** 资料类别 → 图例里的中文。和 `storyEntityKindLabel` 同一套词，只是桶更粗。 */
export const ENTITY_KIND_LEGEND: { label: string; kind: string }[] = [
  { label: '人物', kind: 'character' },
  { label: '地点', kind: 'place' },
  { label: '组织 / 势力', kind: 'organization' },
  { label: '物件 / 术语', kind: 'object' },
  { label: '世界观 / 规则', kind: 'world' },
];

/** 章节与故事线不用点色分，用整颗胶囊底色分：它们是结构，不是资料。 */
export function structuralNodeClass(type: string): string {
  if (type === 'chapter') return 'bg-inset text-ink-2';
  if (type === 'thread') return 'bg-accent-tint text-accent-ink';
  return 'bg-surface text-ink-2';
}

/**
 * 图谱搜索命中哪一处。只返回"命中标题"时，作者看到的是一排同名节点，却不知道为什么
 * 搜「示例人物」会跳出「示例人物」。
 */
export interface SearchMatch {
  field: 'label' | 'alias' | 'summary';
  /** 命中的那段上下文（别名原样、简介截断），给结果行当副标题。 */
  context: string;
}

export function matchNode(
  node: { label: string; aliases?: string[]; summary?: string },
  term: string,
): SearchMatch | null {
  const needle = term.trim().toLocaleLowerCase();
  if (!needle) return null;
  if (node.label.toLocaleLowerCase().includes(needle)) return { field: 'label', context: '' };
  for (const alias of node.aliases ?? []) {
    if (alias.toLocaleLowerCase().includes(needle)) return { field: 'alias', context: alias };
  }
  const summary = node.summary ?? '';
  const at = summary.toLocaleLowerCase().indexOf(needle);
  if (at >= 0) {
    const start = Math.max(0, at - 12);
    const end = Math.min(summary.length, at + needle.length + 24);
    return {
      field: 'summary',
      context: `${start > 0 ? '…' : ''}${summary.slice(start, end)}${end < summary.length ? '…' : ''}`,
    };
  }
  return null;
}
