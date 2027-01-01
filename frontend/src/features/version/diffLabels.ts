/**
 * 正典差异里的"说人话"。
 *
 * 快照行是给恢复用的，字段名和主键都偏机器；作者看到的是「谁改了什么」。
 * 这里把一行映射成一句可读的摘要，并保证**绝不**把裸 id 当标签显示。
 */

export interface DiffLabelContext {
  /** `ent_*` → 人物/地点名。 */
  entityNames: Map<string, string>;
  /** `chapter_*` → 章节标题。 */
  chapterTitles: Map<string, string>;
}

const ID_PREFIXES =
  /^(?:blueprint_rev|blueprint_draft|chapter_rev|commit|proposal|fact|ent|evt|pos|thread|job|rev|org|mfield|mtype)_([0-9a-f][0-9a-f-]{5,})(?:-r[0-9a-f]{6})*$/;

const FIELD_LABELS: Record<string, string> = {
  scope_key: '范围',
  chapter_id: '章节',
  chapter_ids: '涉及章节',
  current_revision_id: '当前版本',
  chapter_revision_id: '正文版本',
  adopted_at: '采用时间',
  adopted_revision_id: '采用版本',
  content_hash: '内容摘要',
  note_path: '文件',
  title: '标题',
  status: '状态',
  subject_entity_id: '主语',
  object_entity_id: '宾语',
  object_value: '宾语',
  predicate: '关系词',
  relation_type: '关系类型',
  source_entity_id: '起点',
  target_entity_id: '终点',
  event_type: '事件',
  job_id: '任务',
  story_commit_id: '提交',
  seq: '序号',
  task: '任务',
  kind: '类别',
  label: '名称',
  summary: '摘要',
  pov_entity_id: '视角人物',
  participant_entity_ids: '出场人物',
  entity_ids: '涉及人物',
  confidence: '置信度',
  contract: '章节信息',
  metadata: '附加信息',
  input: '输入',
  result: '结果',
  payload: '详细内容',
  evidence: '证据',
  dependency: '依赖',
  goals: '本章目标',
  blueprint: '蓝图',
  thread_plans: '故事线安排',
  outline: '分场提纲',
  purpose: '本章目的',
  direction: '走向说明',
  conflict_and_emotion: '冲突与情绪要求',
  author_notes: '作者备注',
  references: '资料引用',
  chapter_notes: '章节备注',
  style_requirements: '风格要求',
  style_profile: '文风',
  pov_distance: '叙事视角距离',
  sentence_rhythm: '句式与对话节奏',
  default_scene_type: '适用场景',
  anti_ai_strictness: '减少 AI 腔',
  dialogue_ratio_hint: '对话占比参考',
  custom_banned_phrases: '禁用词',
  voice_exemplars: '语感示范样稿',
  contrast_pairs: '改写对照',
  ai_pattern: '避免的表达',
  preferred: '建议改写',
  character_voice_cards: '角色声音卡',
  entity_id: '角色编号',
  name: '名称',
  gender: '性别',
  appearance: '外貌',
  personality: '性格',
  preferences: '喜好',
  background: '背景',
  scope: '适用范围',
  conditions: '触发条件',
  effect: '效果',
  limits_exceptions: '限制与例外',
  era_context: '时代背景',
  geography: '地理',
  society: '社会',
  operations: '运作方式',
  stance: '立场',
  influence: '影响力',
  methods: '手段',
  place_type: '地点类别',
  environment: '环境',
  notable_features: '显著特征',
  access_limits: '进入限制',
  aliases_json: '别名',
  domain: '所属领域',
  usage_note: '使用说明',
  category: '类别',
  appearance_material: '外观与材质',
  function: '用途',
  limits_cost: '限制与代价',
  value: '内容',
  value_type: '字段类型',
  owner_entity_id: '私有归属',
  field_label: '字段名',
  field_id: '字段',
  field_ids_json: '关联字段',
  display_fields_json: '展示字段',
  field_kind: '字段类别',
  type_id: '资料类型',
  type_key: '适用类型',
  base_kind: '基础类型',
  highlight_order: '重点顺序',
  sort_order: '排序',
  model_policy: '模型可见范围',
  reference_status: '引用状态',
  active: '启用',
  config_json: '字段设置',
  revision_id: '修订版本',
  calendar_name: '历法名称',
  era_name: '纪元名称',
  smallest_unit: '最小单位',
  conventions: '时间约定',
  before_json: '变化前',
  after_json: '变化后',
  evidence_json: '依据',
  unit: '单位',
  initial_value: '初始值',
  quantity_after: '剩余数量',
  value_after: '变化后',
  status_badge: '状态标记',
  speech_traits: '说话习惯',
  catchphrases: '口头禅',
  taboo_phrases: '禁用表达',
  dialogue_example: '典型对白',
  reference_isolation: '参考作品',
  template_name: '参考作品名称',
  source_analysis_path: '拆书笔记路径',
  forbidden_proper_nouns: '隔离专名',
  local_replacement_hints: '替换提示',
  premise: '创作前提',
  themes: '主题',
  synopsis: '故事梗概',
  structure: '整体结构',
  schema_version: '格式版本',
  thread_id: '故事线',
  note: '说明',
  text: '内容',
  source: '来源',
  created_at: '建立时间',
  updated_at: '更新时间',
};

const TASK_LABELS: Record<string, string> = {
  'story.rag_index.refresh': '重建检索索引',
  'story.narrative.run': '起草正文',
  'story.audit.run': '审阅文稿',
  'story.material.workflow': '资料核对',
};

const STATUS_LABELS: Record<string, string> = {
  queued: '排队',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  outcome_unknown: '结果未知',
  active: '有效',
  archived: '已归档',
  open: '未收束',
  closed: '已收束',
  planned: '未开始',
  drafting: '写作中',
  completed: '已完成',
  committed: '已提交',
  pending: '待处理',
  rejected: '已驳回',
};

const EVENT_LABELS: Record<string, string> = {
  queued: '排队',
  started: '开始',
  succeeded: '完成',
  failed: '失败',
  cancelled: '取消',
  progress: '进度',
  outcome_unknown: '结果未知',
};

export function shortId(value: unknown): string {
  const text = String(value ?? '');
  const match = ID_PREFIXES.exec(text);
  return match ? `#${match[1].slice(0, 8)}` : text;
}

function nameFor(ctx: DiffLabelContext, id: unknown): string {
  const key = String(id ?? '');
  if (!key) return '';
  return ctx.entityNames.get(key) ?? ctx.chapterTitles.get(key) ?? shortId(key);
}

function summarize(collection: string, item: Record<string, unknown>, ctx: DiffLabelContext): string {
  if (collection === 'time_settings') return '故事历法';
  if (collection === 'settlements') return nameFor(ctx, item.chapter_id) || '章节结算';
  if (collection === 'material_options') return [item.field_label, item.label].filter(Boolean).join(' · ');
  if (collection === 'entity_profiles' || collection === 'story_entity_resources' || collection === 'story_resource_deltas'
    || collection === 'state_changes' || collection.startsWith('material_')) {
    const owner = nameFor(ctx, item.entity_id || item.owner_entity_id);
    const label = [owner, item.field_label || item.label || item.name].filter(Boolean).join(' · ');
    if (label) return label;
  }
  if (collection === 'facts') {
    const subject = nameFor(ctx, item.subject_entity_id);
    const object = item.object_entity_id
      ? nameFor(ctx, item.object_entity_id)
      : String(item.object_value ?? '');
    const predicate = String(item.predicate ?? '');
    const sentence = [subject, predicate, object].filter(Boolean).join(' ');
    if (sentence) return sentence;
  }
  if (collection === 'relationships') {
    const type = String(item.relation_type ?? '');
    return [nameFor(ctx, item.source_entity_id), type, nameFor(ctx, item.target_entity_id)]
      .filter(Boolean)
      .join(' ');
  }
  if (collection === 'jobs') {
    const task = String(item.task ?? '');
    const label = TASK_LABELS[task] ?? task;
    const status = STATUS_LABELS[String(item.status ?? '')] ?? String(item.status ?? '');
    return [label, status].filter(Boolean).join(' · ');
  }
  if (collection === 'job_events') {
    const type = String(item.event_type ?? '');
    const label = EVENT_LABELS[type] ?? STATUS_LABELS[type] ?? type;
    return label || shortId(item.id);
  }
  if (typeof item.status === 'string' && typeof item.title !== 'string' && typeof item.name !== 'string') {
    const status = STATUS_LABELS[item.status] ?? item.status;
    const kind = String(item.kind ?? item.type ?? '');
    if (kind || status) return [kind, status].filter(Boolean).join(' · ');
  }
  for (const field of ['name', 'title', 'label', 'path', 'summary', 'kind', 'type']) {
    const value = item[field];
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return shortId(item.id);
}

/** 一行差异的标题。`collection` 决定用哪几个字段说话。 */
export function describeItem(
  collection: string,
  item: Record<string, unknown>,
  ctx: DiffLabelContext,
): string {
  const text = summarize(collection, item, ctx);
  // 摘要退化成 id 时，至少让人知道这是哪一族。
  return text && text !== shortId(item.id) ? text : `${shortId(item.id)}`;
}

export function fieldLabel(field: string): string {
  return FIELD_LABELS[field] ?? field;
}

/** ISO 时间戳直接铺出来没人读得下去：折成「2026-12-11 12:46」。 */
function formatTime(text: string): string {
  const parsed = new Date(text);
  if (Number.isNaN(parsed.getTime())) return text;
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} `
    + `${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
}

const ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/;
const MAX_TEXT = 120;

function shortenText(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  return clean.length > MAX_TEXT ? `${clean.slice(0, MAX_TEXT)}…` : clean;
}

/** 结构化字段不铺 JSON：数组说条数，对象说字段数，长文本截断。 */
function summarizeStructured(value: unknown): string {
  if (Array.isArray(value)) {
    return value.length === 0 ? '—' : `${value.length} 条`;
  }
  if (value && typeof value === 'object') {
    const keys = Object.keys(value);
    return keys.length === 0 ? '—' : `${keys.length} 项`;
  }
  return String(value);
}

/** 字段值同样走名字表：`ent_31b2…` 显示成人名，版本号显示成短号。 */
export function describeValue(
  collection: string,
  field: string,
  value: unknown,
  ctx: DiffLabelContext,
): string {
  if (value === null || value === undefined || value === '') return '—';
  if (Array.isArray(value)) {
    if (value.length === 0) return '—';
    const names = value.map((entry) =>
      typeof entry === 'string' && field.endsWith('_ids') ? nameFor(ctx, entry) : String(entry),
    );
    return names.join('、');
  }
  if (typeof value === 'string') {
    if (ISO_TIMESTAMP.test(value)) return formatTime(value);
    if (field === 'entity_id' || field.endsWith('_entity_id')) return nameFor(ctx, value);
    if (collection === 'material_values' && field === 'value' && ctx.entityNames.has(value)) return nameFor(ctx, value);
    if (field === 'model_policy') {
      if (value === 'author_only') return '仅作者可见';
      if (value === 'canon') return '可用于创作';
    }
    if (field.endsWith('_thread_id') || field === 'thread_id') return shortId(value);
    if (field === 'status') return STATUS_LABELS[value] ?? value;
    if (field === 'chapter_id' || field === 'story_commit_id' || field.endsWith('_revision_id')) {
      return ctx.chapterTitles.get(value) ?? shortId(value);
    }
    return shortenText(shorter(value, collection));
  }
  if (typeof value === 'object') return summarizeStructured(value);
  return String(value);
}

export interface ChangeLine {
  label: string;
  before: string;
  after: string;
}

/**
 * 一个字段的变化拆成若干行。对象（章节契约、蓝图、载荷）再往下拆一层——
 * 作者要看的是「目标改了」「采用版本换了」，不是一整页 JSON。
 */
function itemText(item: unknown): string {
  if (!item || typeof item !== 'object') return String(item ?? '');
  const row = item as Record<string, unknown>;
  for (const key of ['text', 'note', 'title', 'label', 'name', 'summary']) {
    if (typeof row[key] === 'string' && row[key]) return shortenText(String(row[key]));
  }
  return '';
}

function itemKey(item: unknown, index: number): string {
  if (!item || typeof item !== 'object') return `第 ${index + 1} 条`;
  const row = item as Record<string, unknown>;
  for (const key of ['id', 'thread_id', 'goal_id', 'beat_id']) {
    if (typeof row[key] === 'string' && row[key]) return String(row[key]);
  }
  return `第 ${index + 1} 条`;
}

function keyLabel(key: string): string {
  return key.startsWith('第') ? key : shortId(key);
}

/** 数组（目标、提纲、故事线安排）按 id 对齐：说清哪一条新增/移除/改写。 */
function describeArrayChange(
  label: string,
  before: unknown[],
  after: unknown[],
): ChangeLine[] {
  const left = new Map(before.map((item, index) => [itemKey(item, index), item]));
  const right = new Map(after.map((item, index) => [itemKey(item, index), item]));
  const lines: ChangeLine[] = [];
  for (const [key, item] of right) {
    const previous = left.get(key);
    if (previous === undefined) {
      lines.push({ label: `${label} · 新增`, before: '—', after: itemText(item) || keyLabel(key) });
      continue;
    }
    if (JSON.stringify(previous) !== JSON.stringify(item)) {
      lines.push({
        label: `${label} · ${keyLabel(key)}`,
        before: itemText(previous) || '—',
        after: itemText(item) || '—',
      });
    }
  }
  for (const [key, item] of left) {
    if (!right.has(key)) {
      lines.push({ label: `${label} · 移除`, before: itemText(item) || keyLabel(key), after: '—' });
    }
  }
  if (lines.length === 0) {
    // 内容一致但顺序或字段细节不同：至少把条数说清楚。
    return [{ label, before: `${before.length} 条`, after: `${after.length} 条` }];
  }
  return lines.map((line) => ({
    ...line,
    before: shortenText(line.before),
    after: shortenText(line.after),
  }));
}

export function describeChange(
  collection: string,
  field: string,
  before: unknown,
  after: unknown,
  ctx: DiffLabelContext,
  depth = 0,
): ChangeLine[] {
  if (Array.isArray(before) || Array.isArray(after)) {
    const left = Array.isArray(before) ? before : [];
    const right = Array.isArray(after) ? after : [];
    const [head, ...rest] = field.split('.');
    const label = rest.length > 0
      ? `${labelFor(head)} · ${rest.map(labelFor).join(' · ')}`
      : labelFor(head);
    return describeArrayChange(label, left, right);
  }
  const bothObjects = isPlainObject(before) && isPlainObject(after);
  if (bothObjects && depth < 2) {
    const left = before as Record<string, unknown>;
    const right = after as Record<string, unknown>;
    const keys = [...new Set([...Object.keys(left), ...Object.keys(right)])];
    const lines: ChangeLine[] = [];
    for (const key of keys) {
      if (JSON.stringify(left[key]) === JSON.stringify(right[key])) continue;
      lines.push(
        ...describeChange(
          collection,
          `${field}.${key}`,
          left[key],
          right[key],
          ctx,
          depth + 1,
        ),
      );
    }
    return lines.length > 0 ? lines : [
      { label: labelFor(field), before: summarizeStructured(before), after: summarizeStructured(after) },
    ];
  }
  const [head, ...rest] = field.split('.');
  const label = rest.length > 0
    ? `${labelFor(head)} · ${rest.map(labelFor).join(' · ')}`
    : labelFor(head);
  return [{
    label,
    before: describeValue(collection, field.split('.').pop() ?? field, before, ctx),
    after: describeValue(collection, field.split('.').pop() ?? field, after, ctx),
  }];
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function labelFor(field: string): string {
  return FIELD_LABELS[field] ?? field;
}

/** `fact_59a8…` 这类主键在正文里也只留短号。 */
function shorter(text: string, _collection: string): string {
  return ID_PREFIXES.test(text) ? shortId(text) : text;
}
