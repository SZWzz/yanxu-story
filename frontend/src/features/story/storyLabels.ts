/** Chinese, author-facing labels for Story data enums. Values sent to the API stay canonical IDs. */
export type StoryRelationTypeOption = {
  id: string;
  label?: string;
  aliases?: readonly string[];
  direction?: string;
};

export const BUILTIN_KIND_LABELS: Record<string, string> = {
  character: '人物',
  place: '地点',
  location: '地点',
  organization: '组织',
  faction: '势力',
  worldview: '世界设定',
  world: '世界设定',
  world_rule: '世界规则',
  object: '物件',
  item: '物件',
  term: '术语',
  event: '事件',
  thread: '伏笔',
  fact: '事实',
};

/**
 * 资料库的**展示分组**：历史别名并进规范类型的那一组，行的原 kind/ID 不变
 * （计划 AM02：`location→place`、`item→object`）。
 */
const MATERIAL_DISPLAY_GROUPS: Record<string, string> = {
  location: 'place',
  item: 'object',
};

/** 资料库分组的固定顺序：先作者最常看的几类；表外的自定义类型按首次出现追在后面。 */
export const MATERIAL_GROUP_ORDER: readonly string[] = [
  'character', 'place', 'organization', 'faction', 'object', 'world', 'world_rule', 'term',
];

export function materialDisplayGroupId(kind: string): string {
  return MATERIAL_DISPLAY_GROUPS[kind] ?? kind;
}

const RELATION_TYPE_LABEL_FALLBACKS: Record<string, string> = {
  romantic: '恋爱',
  spouse: '夫妻',
  engaged: '订婚',
  ex_spouse: '前任',
  parent_child: '亲子',
  siblings: '兄弟姐妹',
  friend: '朋友',
  rival: '对手',
  mentor: '导师',
  member_of: '成员',
  leader_of: '领导',
  allied_with: '盟友',
  hostile_to: '敌对',
  informant_of: '线人',
  former_member_of: '曾属于',
  located_in: '位于',
  contains: '包含',
  participates_in: '参与',
};

const RELATION_STATUS_LABELS: Record<string, string> = {
  active: '有效',
  ended: '已结束',
  rumored: '传闻',
  secret: '保密',
  disputed: '有争议',
  unknown: '未知',
};

const ENTITY_STATUS_LABELS: Record<string, string> = {
  active: '已确认',
  archived: '已归档',
  stale: '待核实',
};

const FACT_STATUS_LABELS: Record<string, string> = {
  active: '已确认',
  superseded: '已被取代',
  disputed: '有争议',
  archived: '已归档',
};

const THREAD_STATUS_LABELS: Record<string, string> = {
  open: '进行中',
  resolved: '已收束',
  dormant: '暂搁',
  archived: '已归档',
};

const CONFIDENCE_LABELS: Record<string, string> = {
  confirmed: '已确认',
  probable: '较可信',
  uncertain: '待确认',
};

function hasChinese(value: string): boolean {
  return /[\u3400-\u9fff]/.test(value);
}

export function storyRelationTypeLabel(
  id: string,
  types: readonly StoryRelationTypeOption[] = [],
): string {
  const exact = types.find((type) => type.id === id);
  const chineseAlias = exact?.aliases?.find(hasChinese);
  if (chineseAlias) return chineseAlias;
  if (exact?.label && hasChinese(exact.label)) return exact.label;

  // Older vault rows may have stored the relation status as an ID suffix,
  // such as `located_in_active`; keep the API value untouched and localize its type.
  const baseId = id.replace(/_(?:active|ended|rumored|secret|disputed|unknown)$/, '');
  if (baseId !== id) return storyRelationTypeLabel(baseId, types);

  return RELATION_TYPE_LABEL_FALLBACKS[id] ?? '其他关系';
}

export function storyRelationshipStatusLabel(status: string): string {
  return RELATION_STATUS_LABELS[status] ?? '未知状态';
}

export function storyEntityStatusLabel(status: string): string {
  return ENTITY_STATUS_LABELS[status] ?? '未知状态';
}

export function storyFactStatusLabel(status: string): string {
  return FACT_STATUS_LABELS[status] ?? '未知状态';
}

export function storyThreadStatusLabel(status: string): string {
  return THREAD_STATUS_LABELS[status] ?? '未知状态';
}

export function storyConfidenceLabel(confidence: string): string {
  return CONFIDENCE_LABELS[confidence] ?? '未注明';
}

export function storyEntityKindLabel(kind: string, serverLabel?: string): string {
  return BUILTIN_KIND_LABELS[kind] ?? serverLabel ?? kind;
}
