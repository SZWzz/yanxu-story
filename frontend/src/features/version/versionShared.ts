/**
 * 版本管理页共用常量、布局类与错误文本翻译。
 */

export const SPLIT_LAYOUT =
  'grid h-full min-h-0 grid-cols-1 grid-rows-[240px_minmax(0,1fr)] @3xl:grid-cols-[340px_1fr] @3xl:grid-rows-1';
export const SPLIT_LIST = 'flex min-h-0 flex-col border-b border-line-soft bg-page @3xl:border-b-0 @3xl:border-r';

export const COLLECTION_LABELS: Record<string, string> = {
  entities: '人物与设定',
  relationships: '关系',
  blueprint_heads: '已采用的蓝图',
  chapters: '章节',
  facts: '事实',
  threads: '故事线',
  audits: '审阅',
  findings: '发现的问题',
  waivers: '允许保留的问题',
  proposal_meta: '提案附注',
  jobs: '任务',
  job_events: '任务进度',
  catalogs: '资料目录',
  catalog_members: '目录成员',
  positions: '故事位置',
  position_edges: '位置先后',
  relationship_episodes: '关系阶段',
  events: '事件',
  thread_nodes: '故事线节点',
  cognitions: '人物认知',
  disclosures: '读者已知信息',
  visibility_grants: '视角人物可见范围',
  assets: '形象图',
  card_sets: '卡片组',
  story_cards: '故事卡',
  narrative_runs: '生成记录',
  draft_candidates: '草稿候选',
  setting_candidates: '设定候选',
  delivery_artifacts: '交付成果',
};

export function changedFields(before: Record<string, unknown>, after: Record<string, unknown>): string[] {
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  return [...keys].filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]));
}

export function dayOf(iso: string): string {
  return iso.slice(0, 10);
}

export function timeOf(iso: string): string {
  return iso.slice(11, 16);
}

export function blueprintWriteErrorText(
  result:
    | { kind: 'conflict'; message: string }
    | { kind: 'refused'; message: string }
    | { kind: 'unknown'; detail: string }
    | { kind: 'unauthorized' }
    | { kind: 'not-found' },
  fallback: string,
): string {
  if (result.kind === 'conflict' || result.kind === 'refused') return result.message || fallback;
  if (result.kind === 'unknown') return result.detail || fallback;
  if (result.kind === 'unauthorized') return '需要登录后再操作。';
  return '目标版本或蓝图不存在。';
}
