/**
 * 作者面向的统一中文文案与可读值格式化（Wave 3A / W3A-T2）。
 *
 * 将服务端内部枚举、状态码、错误码与嵌套对象转换成自然中文，避免界面直接暴露
 * `close_third`、`action_short`、`provider_unavailable`、`[object Object]` 等工程术语。
 */

export const CANON_PROPOSAL_KIND_LABELS: Record<string, string> = {
  entity_create: '新建设定',
  entity_update: '更新设定',
  entity_delete: '删除设定',
  relationship_create: '新建关系',
  relationship_update: '更新关系',
  relationship_delete: '删除关系',
  fact_create: '新建事实',
  fact_update: '更新事实',
  fact_delete: '删除事实',
  thread_create: '新建故事线',
  thread_update: '更新故事线',
  thread_delete: '删除故事线',
  material_update: '资料变更',
  material_change: '资料变更',
  chapter_create: '新建章节',
  chapter_update: '修改章节信息',
  semantic_refactor: '统一修改故事内容',
  story_changeset: '一组故事资料修改',
  story_change: '设定变更',
  story_time_model_update: '时间模型变更',
  story_position_create: '新建故事位置',
  story_position_precedence_create: '位置先后关系变更',
};

export function canonProposalKindLabel(kind?: string | null): string {
  if (!kind) return '设定提案';
  return CANON_PROPOSAL_KIND_LABELS[kind] ?? kind;
}

export const MEMORY_KIND_LABELS: Record<string, string> = {
  preference: '偏好',
  workflow: '流程',
  lesson: '经验',
  constraint: '约束',
  summary: '摘要',
};

export function memoryKindLabel(kind: string): string {
  return MEMORY_KIND_LABELS[kind] ?? (kind || '其他');
}

export const POV_DISTANCE_LABELS: Record<string, string> = {
  unspecified: '未指定',
  close_third: '贴身第三人称限知',
  first_person: '第一人称限知',
  omniscient: '节制全知视角',
};

export function povDistanceLabel(value?: string | null): string {
  if (!value) return '未指定';
  return POV_DISTANCE_LABELS[value] ?? value;
}

export const SENTENCE_RHYTHM_LABELS: Record<string, string> = {
  unspecified: '默认自然节奏',
  action_short: '短句动作推动',
  balanced: '张弛交替',
  atmospheric_long: '氛围细描',
  dialogue_driven: '对白主导',
};

export function sentenceRhythmLabel(value?: string | null): string {
  if (!value) return '默认自然节奏';
  return SENTENCE_RHYTHM_LABELS[value] ?? value;
}

const SCENE_BEAT_KIND_LABELS: Record<string, string> = {
  scene: '场景',
  opening: '开篇切入',
  conflict: '冲突回合',
  reveal: '揭示信息',
  hook: '章末钩子',
};

export function beatKindLabel(kind: string): string {
  return Object.hasOwn(SCENE_BEAT_KIND_LABELS, kind) ? SCENE_BEAT_KIND_LABELS[kind] : kind || '场景';
}

export const SCENE_TYPE_LABELS: Record<string, string> = {
  auto: '自动随场景切换',
  confrontation: '对峙戏',
  action: '打斗/突围',
  daily: '日常/过渡',
  investigation: '探案/查验',
  general: '常规叙事',
};

export function sceneTypeLabel(value?: string | null): string {
  if (!value) return '自动随场景切换';
  return SCENE_TYPE_LABELS[value] ?? value;
}

export const ANTI_AI_LABELS: Record<string, string> = {
  strict: '严格',
  standard: '标准',
  off: '关闭',
};

export function antiAiStrictnessLabel(value?: string | null): string {
  if (!value) return '标准';
  return ANTI_AI_LABELS[value] ?? value;
}

export const CONTINUITY_TRANSITION_MODE_LABELS: Record<string, string> = {
  direct: '直接承接',
  time_skip: '时间跳跃',
  pov_shift: '视角切换',
  flashback: '插叙回溯',
  parallel: '支线并行',
};

export function continuityTransitionModeLabel(value?: string | null): string {
  if (!value) return '直接承接';
  return CONTINUITY_TRANSITION_MODE_LABELS[value] ?? value;
}

export const CONTINUITY_STATUS_LABELS: Record<string, string> = {
  no_predecessor: '这是第一章',
  aligned: '与上一章衔接一致',
  unlinked: '待填写章首情况',
  explicit_jump: '已注明过渡方式',
  entry_drift: '章首缺少衔接信息',
  predecessor_changed: '上一章蓝图有改动',
  settlement_updated: '上一章的章末回顾已更新',
};

export function continuityStatusLabel(value?: string | null): string {
  if (!value) return '未知状态';
  return CONTINUITY_STATUS_LABELS[value] ?? '衔接情况待核对';
}

export const CONTINUITY_SOURCE_KIND_LABELS: Record<string, string> = {
  author_settlement: '作者修订的章末回顾',
  auto_settlement: '自动生成的章末回顾',
  author_edited: '作者修订的章末回顾',
  auto_settled: '自动生成的章末回顾',
  blueprint_exit: '蓝图中的章末安排',
  blueprint_empty: '上一章还没有章末安排',
  none: '没有上一章',
};

export function continuitySourceKindLabel(value?: string | null): string {
  if (!value) return '蓝图中的章末安排';
  return CONTINUITY_SOURCE_KIND_LABELS[value] ?? '来源待核对';
}

export const SETTLEMENT_STATUS_LABELS: Record<string, string> = {
  pending: '待生成章末回顾',
  settled: '已生成章末回顾',
  author_edited: '作者修订的章末回顾',
  failed: '章末回顾生成失败',
};

export function settlementStatusLabel(value?: string | null): string {
  if (!value) return '尚未生成章末回顾';
  return SETTLEMENT_STATUS_LABELS[value] ?? '回顾状态待核对';
}

export const SETTLEMENT_ORIGIN_LABELS: Record<string, string> = {
  auto: '自动整理',
  author: '作者修正',
};

export function settlementOriginLabel(value?: string | null): string {
  if (!value) return '自动整理';
  return SETTLEMENT_ORIGIN_LABELS[value] ?? value;
}

export const SEAM_RULE_LABELS: Record<string, string> = {
  'seam.time_jump': '时间衔接不清',
  'seam.location_jump': '地点突然变化',
  'seam.state_mismatch': '状态或认知矛盾',
  'seam.emotion_reset': '情绪变化突然',
  'seam.predecessor_stale': '上一章有改动，请核对衔接',
  'seam.entry_missing_anchors': '章首缺少衔接信息',
};

export function seamRuleLabel(ruleId?: string | null): string {
  if (!ruleId) return '章节衔接提示';
  return SEAM_RULE_LABELS[ruleId] ?? ruleId;
}

export const FINDING_SEVERITY_LABELS: Record<string, string> = {
  error: '严重',
  warning: '警告',
  info: '提示',
};

export function findingSeverityLabel(severity?: string | null): string {
  if (!severity) return '提示';
  return FINDING_SEVERITY_LABELS[severity] ?? severity;
}

export const RUN_STATUS_LABELS: Record<string, string> = {
  active: '进行中',
  closed: '已结束',
  converged: '已得出结论',
  idle: '尚未开始',
  queued: '排队中',
  running: '运行中',
  waiting: '等待确认',
  waiting_user: '等待作者确认',
  suspended: '等待作者批准',
  succeeded: '已完成',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  canceled: '已取消',
  aborted: '已中止',
  staged: '待审阅',
  paused: '已暂停',
  planned: '计划中',
  applied: '已应用',
  reconciled: '已核对',
  stale: '已被取代',
  unknown: '未知',
  outcome_unknown: '结果待核对',
};

export function runStatusLabel(status?: string | null): string {
  if (!status) return '未知';
  return RUN_STATUS_LABELS[status] ?? '状态待核对';
}

export const ERROR_CODE_LABELS: Record<string, string> = {
  network: '连接中断，请检查网络或写作服务是否已启动',
  delivery_blocked: '请先处理交付检查中的问题',
  'http error': '未能获取结果，请稍后核对',
  'unexpected error': '暂时无法确认结果，请稍后核对',
  settlement_invalid_output: '无法读取这次章末回顾，请重新生成',
  provider_unavailable: '模型服务暂不可用',
  provider_timeout: '等待模型回复超时，请稍后重试',
  provider_rate_limited: '模型服务繁忙，请稍后重试',
  provider_context_overflow: '内容超过模型可读长度，请缩短材料或整理对话',
  provider_failed: '模型未能完成这次任务',
  provider_invalid_output: '模型的回复无法使用，请重新生成',
  invalid_model_output: '模型的回复无法使用，请重新生成',
  provider_auth_error: '模型服务未通过验证，请检查 API 密钥和访问权限',
  interaction_expired: '确认已过期',
  cancelled: '已取消',
  canceled: '已取消',
  agent_failed: '任务执行失败',
  agent_state_conflict: '状态冲突',
  outcome_unknown: '结果待核对',
  bad_json: '无法读取文件，请检查 JSON 格式',
  bad_schema: '文件内容不符合要求，请检查格式',
  not_found: '目标不存在',
  unauthorized: '需要登录',
  forbidden: '没有权限',
  timeout: '操作超时',
  network_error: '网络连接失败',
  no_predecessor_chapter: '没有可对比的上一章',
  prev_chapter_not_found: '上一章不存在',
  chapter_content_empty: '章节正文为空',
  chapter_not_found: '章节不存在',
  seam_review_invalid_output: '衔接检查结果格式无效',
  blind_reader_invalid_output: '盲读审稿结果格式无效',
  blind_reader_failed: '盲读审稿执行失败',
  reader_position_required: '请先选择读到哪一章',
  reader_scope_future_chapter: '盲读范围不能包含未来章节',
  invalid_blind_reader_persona: '盲读读者画像无效',
  invalid_custom_persona_note: '自定义画像说明无效或过长',
  invalid_window_chapters: '请选择最近 1 至 5 章',
  settlement_not_ready: '请先生成章末回顾',
};

export function errorCodeLabel(code?: string | null): string {
  if (!code) return '未知原因';
  return Object.hasOwn(ERROR_CODE_LABELS, code) ? ERROR_CODE_LABELS[code] : '暂时无法确定原因';
}

/** 只转换展示文案，判断是否可以重试仍使用原来的错误类型。 */
export function authorErrorDetail(detail?: string | null): string {
  const text = detail?.trim() ?? '';
  if (!text) return '暂时无法确定原因';
  if (Object.hasOwn(ERROR_CODE_LABELS, text)) return errorCodeLabel(text);
  const http = /^http[ _-]?(\d{3})$/i.exec(text);
  if (http) {
    switch (Number(http[1])) {
      case 401: return '请重新登录';
      case 403: return '没有操作权限，请检查账号和项目权限';
      case 404: return '找不到这项内容，请刷新后查看';
      case 408:
      case 504: return '等待超时，请先核对操作结果';
      case 409: return '当前内容可能有变化，请先核对最新版本';
      case 413: return '内容过大，请分成几部分处理';
      case 422: return '请检查填写的内容是否完整、格式是否正确';
      case 429: return '操作过于频繁，请稍后再试';
      default: return '服务暂时无法完成操作，请稍后核对结果';
    }
  }
  if (/^(malformed|invalid|unexpected)\b/i.test(text) || /响应(缺少|格式|结构|形状|不完整)|回执格式|不是一行列表|^delivery preview 缺少/.test(text)) {
    return '收到的内容不完整或无法读取，请刷新后核对';
  }
  if (/^(?:a matching operation is still running|journal still running)$/i.test(text)) return '上一次操作仍在进行';
  if (/^[a-z][a-z0-9]*(_[a-z0-9]+)+$/i.test(text)) return '暂时无法确定原因';
  return text;
}

export const REASON_CODE_LABELS: Record<string, string> = {
  missing_evidence: '缺少依据',
  budget_exceeded: '超出本次用量上限',
  excluded: '未纳入本次范围',
  truncated: '内容过长，仅显示一部分',
  not_selected: '未选中',
  policy_excluded: '根据当前设置跳过',
  pov_excluded: '超出当前视角可见范围',
  stale: '内容已过期',
  disabled: '未启用',
  schema_missing: '资料尚未准备好',
  database_missing: '暂时无法读取资料',
  project_not_enabled: '当前项目未开启',
  required_tool_unavailable: '所需工具暂不可用',
  author_paused: '作者暂停',
  author_cancelled: '作者取消',
  author_revoked: '作者撤销批准',
  author_replan: '作者请求重规划',
  product: '授权不是给这款产品的',
  plan: '授权档位不受支持',
  features: '授权里的能力列表不合法',
  signature: '签名校验不通过',
  no_public_key: '未配置签发公钥',
  unreadable: '文件不可读取',
  unknown: '原因未知',
};

export function reasonCodeLabel(code?: string | null): string {
  if (!code) return '原因未知';
  return REASON_CODE_LABELS[code] ?? '暂时无法确定原因';
}

export const GAP_KIND_LABELS: Record<string, string> = {
  knowledge_gap: '认知缺口',
  cognition_gap: '认知缺口',
  spoiler: '潜在剧透',
  missing_evidence: '缺少证据',
  unverified: '未核验',
  contradiction: '设定冲突',
  continuity: '连贯性问题',
  timeline: '时间线冲突',
  character_voice: '人物口吻偏差',
  motivation: '动机不清',
};

export function gapKindLabel(kind?: string | null): string {
  if (!kind) return '待核查项';
  return GAP_KIND_LABELS[kind] ?? kind;
}

export const SKILL_RISK_LABELS: Record<string, string> = {
  low: '低风险',
  medium: '中风险',
  high: '高风险',
};

export function skillRiskLabel(risk?: string | null): string {
  if (!risk) return '未知';
  return SKILL_RISK_LABELS[risk] ?? risk;
}

export const APPROVAL_FIELD_LABELS: Record<string, string> = {
  core: '基本资料',
  fields: '资料属性',
  field: '属性',
  changes: '修改内容',
  occurrence: '是否发生',
  visibility: '可见范围',
  notes: '备注',
  type: '类型',
  predicate: '关系',
  object_value: '内容',
  stance: '看法',
  aliases: '别名',
  author_notes: '作者备注',
  chapter_id: '章节',
  command: '命令',
  confirmed: '已确认',
  conflict_and_emotion: '冲突与情绪',
  content: '正文',
  continuity: '跨章承接',
  default_scene_type: '默认场景',
  anti_ai_strictness: 'AI 腔抑制',
  description: '说明',
  direction: '走向',
  emotional_state: '情绪与关系状态',
  entity_id: '设定条目',
  entry_state: '章首情况',
  exit_state: '章末情况',
  fact: '事实',
  goals: '章节目标',
  hook: '章末钩子',
  inherits_from: '承接来源',
  kind: '类型',
  location: '地点',
  message: '说明',
  meta: '附加信息',
  metadata: '补充资料',
  name: '名称',
  open_threads: '未决线索',
  outline: '大纲',
  participant_entity_ids: '出场人物',
  path: '路径',
  pov_distance: '视角距离',
  pov_entity_id: '视角人物',
  pov_knowledge: '视角人物知道的事',
  premise: '创作前提',
  priority: '优先级',
  purpose: '本章目的',
  reason: '原因',
  references: '引用资料',
  relation_type: '关系类型',
  scene_beats: '场景节拍',
  sentence_rhythm: '句式节奏',
  settlement_id: '章末回顾版本',
  blueprint_revision_id: '蓝图版本',
  status: '状态',
  structure: '整体结构',
  style_profile: '文风设置',
  profile: '详细设定',
  'builtin:speech_traits': '说话习惯',
  'builtin:catchphrases': '口头禅',
  'builtin:taboo_phrases': '禁用表达',
  'builtin:dialogue_example': '典型对白',
  style_requirements: '风格要求',
  summary: '简介',
  synopsis: '故事梗概',
  tags: '标签',
  themes: '主题',
  thread_plans: '故事线计划',
  time_anchor: '故事时间',
  title: '标题',
  transition_mode: '过渡方式',
  transition_note: '过渡说明',
  value: '值',
};

export function approvalFieldLabel(field: string): string {
  return APPROVAL_FIELD_LABELS[field] ?? field;
}

const VALUE_ENUM_LABELS: Record<string, string> = {
  ...POV_DISTANCE_LABELS,
  ...SENTENCE_RHYTHM_LABELS,
  ...SCENE_TYPE_LABELS,
  ...ANTI_AI_LABELS,
  ...CONTINUITY_TRANSITION_MODE_LABELS,
  ...MEMORY_KIND_LABELS,
  ...RUN_STATUS_LABELS,
  high: '高',
  normal: '常规',
  medium: '中',
  low: '低',
};

/**
 * 将任意嵌套值（字符串 / 数字 / 布尔 / 数组 / 对象）格式化为作者可读文本。
 * 杜绝 `[object Object]` 与裸 `JSON.stringify`。
 */
export function formatHumanValue(value: unknown, depth = 0): string {
  if (value === null || value === undefined) return '（空）';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'number') return String(value);
  if (typeof value === 'string') {
    const trimmed = value;
    if (!trimmed) return '（空）';
    return VALUE_ENUM_LABELS[trimmed] ?? trimmed;
  }
  if (depth >= 4) return '（内容较深）';
  if (Array.isArray(value)) {
    if (value.length === 0) return '（无）';
    return value.map((item) => formatHumanValue(item, depth + 1)).join('、');
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return '（无）';
    return entries
      .slice(0, 12)
      .map(([k, v]) => `${approvalFieldLabel(k)}：${formatHumanValue(v, depth + 1)}`)
      .concat(entries.length > 12 ? [`…另 ${entries.length - 12} 项`] : [])
      .join('；');
  }
  return String(value);
}

/** 技能编辑器常用的宿主工具中文多选清单。 */
export const COMMON_SKILL_TOOLS: ReadonlyArray<{ id: string; label: string }> = [
  { id: 'read_chapter', label: '读取章节正文' },
  { id: 'list_chapters', label: '查看章节目录' },
  { id: 'write_chapter', label: '写入章节正文' },
  { id: 'read_file', label: '读取项目文件' },
  { id: 'write_file', label: '写入文件' },
  { id: 'apply_patch', label: '修改文件片段' },
  { id: 'search_story', label: '检索故事内容' },
  { id: 'list_story_entities', label: '列出故事设定' },
  { id: 'get_story_entity', label: '读取设定详情' },
  { id: 'read_blueprint', label: '读取故事蓝图' },
  { id: 'stage_blueprint_proposal', label: '暂存蓝图提案' },
  { id: 'stage_fact_change', label: '暂存事实变更' },
  { id: 'stage_relationship_change', label: '暂存关系变更' },
  { id: 'stage_thread_change', label: '暂存伏笔变更' },
  { id: 'create_story_audit', label: '执行连续性审校' },
  { id: 'check_prose_style', label: '检测文风与 AI 腔' },
  { id: 'analyze_chapter_semantics', label: '分析章节语义' },
  { id: 'web_search', label: '联网检索资料' },
  { id: 'web_fetch', label: '读取网页正文' },
];
