export type ToolChipIconKind = 'search' | 'write' | 'run' | 'read' | 'tool';

export interface ToolLabelEntry {
  label: string;
  detail: string;
  running: string;
  icon?: ToolChipIconKind;
}

/**
 * Single source of truth for human-readable Chinese labels across tool chips,
 * running activity indicators, search traces, and approval cards.
 */
export const STORY_TOOL_LABELS: Record<string, ToolLabelEntry> = {
  // Context, goal & agent runtime
  get_current_context: { label: '读取', detail: '获取当前上下文', running: '正在读取当前上下文', icon: 'read' },
  preview_story_context: { label: '预览', detail: '预览故事上下文', running: '正在预览故事上下文', icon: 'read' },
  get_agent_runtime: { label: '查看', detail: '查看运行环境状态', running: '正在查看运行环境', icon: 'read' },
  request_tool_capabilities: { label: '申请', detail: '请求启用工具能力', running: '正在请求工具能力', icon: 'tool' },
  delegate_readonly_analysis: { label: '委派', detail: '分析子代理', running: '正在委派分析子代理', icon: 'tool' },
  delegate_staged_task: { label: '委派', detail: '协作子代理（草案/提案）', running: '正在委派协作子代理', icon: 'tool' },
  continue_child_run: { label: '续派', detail: '继续追问子代理', running: '正在继续追问子代理', icon: 'tool' },
  define_subagent: { label: '定义子代理', detail: '定义会话内专用子代理角色', running: '正在定义专用子代理', icon: 'tool' },
  manage_subagents: { label: '管理子代理', detail: '查看或终止运行中的子代理', running: '正在管理子代理', icon: 'tool' },
  send_subagent_message: { label: '子代理通信', detail: '向子代理发送补充指令或续聊消息', running: '正在向子代理发送消息', icon: 'tool' },
  'artifact.read': { label: '读取', detail: '读取成果正文', running: '正在读取成果正文', icon: 'read' },
  get_goal: { label: '查看', detail: '读取当前任务目标', running: '正在读取任务目标', icon: 'read' },
  create_goal: { label: '创建', detail: '创建任务目标', running: '正在创建任务目标', icon: 'write' },
  update_goal: { label: '更新', detail: '更新任务目标状态', running: '正在更新任务目标', icon: 'write' },

  // Skills & SkillHub
  list_skills: { label: '查看', detail: '查看可用 Agent 技能', running: '正在查看可用技能', icon: 'read' },
  view_skill: { label: '读取', detail: '读取技能指南', running: '正在加载技能指南', icon: 'read' },
  manage_skill: { label: '管理', detail: '修改 Agent 技能', running: '正在准备技能修改', icon: 'write' },
  inspect_attached_skill_archive: { label: '检查', detail: '检查附件技能包', running: '正在检查附件技能包', icon: 'read' },
  install_attached_skill_archive: { label: '安装', detail: '安装技能包', running: '正在准备安装技能包', icon: 'write' },
  skill_store_search: { label: '搜索', detail: '搜索 SkillHub 商店', running: '正在搜索 SkillHub', icon: 'search' },
  skill_store_inspect: { label: '检查', detail: '检查 SkillHub 技能', running: '正在下载并检查 SkillHub 技能', icon: 'read' },

  // Files, web, git & commands
  list_directory: { label: '查看', detail: '浏览工作区目录', running: '正在浏览工作区目录', icon: 'read' },
  read_file: { label: '读取', detail: '读取文件', running: '正在读取文件', icon: 'read' },
  read_document: { label: '读取', detail: '读取项目文档', running: '正在读取项目文档', icon: 'read' },
  write_file: { label: '编辑', detail: '写入文件', running: '正在准备写入文件', icon: 'write' },
  write_document: { label: '写入', detail: '写入项目文稿', running: '正在准备写入文稿', icon: 'write' },
  apply_patch: { label: '编辑', detail: '修改文件片段', running: '正在准备修改文件', icon: 'write' },
  search_files: { label: '检索', detail: '检索工作区文件', running: '正在检索文件', icon: 'search' },
  calculate: { label: '计算', detail: '数值与字数计算', running: '正在计算', icon: 'tool' },
  web_search: { label: '搜索', detail: '网页检索参考资料', running: '正在联网搜索', icon: 'search' },
  web_fetch: { label: '读取', detail: '抓取网页正文', running: '正在读取网页', icon: 'read' },
  run_bash: { label: '运行', detail: '运行只读命令', running: '正在执行只读命令', icon: 'run' },
  git_status: { label: '查看', detail: '查看 Git 变更状态', running: '正在查看 Git 状态', icon: 'read' },
  git_diff: { label: '差异', detail: '查看 Git 修改差异', running: '正在对比 Git 差异', icon: 'read' },

  // Story search, knowledge, memory & history
  search_story: { label: '搜索', detail: '检索故事内容', running: '正在检索故事内容', icon: 'search' },
  get_story_project: { label: '读取', detail: '读取项目概览与元数据', running: '正在读取项目概览', icon: 'read' },
  get_story_rules: { label: '读取', detail: '读取创作规则与约束', running: '正在读取创作规则', icon: 'read' },
  search_story_context: { label: '搜索', detail: '检索相关剧情上下文', running: '正在检索剧情上下文', icon: 'search' },
  open_story_knowledge: { label: '读取', detail: '打开故事知识资料', running: '正在读取故事资料', icon: 'read' },
  search_agent_memory: { label: '搜索', detail: '检索 Agent 记忆', running: '正在检索记忆', icon: 'search' },
  search_agent_history: { label: '搜索', detail: '检索历史对话记录', running: '正在检索历史记录', icon: 'search' },
  open_agent_history: { label: '读取', detail: '查看历史任务明细', running: '正在读取历史任务', icon: 'read' },
  get_agent_memory: { label: '读取', detail: '读取长期记忆条目', running: '正在读取长期记忆', icon: 'read' },
  propose_agent_memory: { label: '暂存', detail: '整理长期记忆候选', running: '正在整理记忆候选', icon: 'write' },
  forget_agent_memory: { label: '删除', detail: '清理 Agent 记忆', running: '正在清理记忆条目', icon: 'write' },

  // Blueprint & chapters
  read_blueprint: { label: '读取', detail: '读取故事蓝图', running: '正在读取故事蓝图', icon: 'read' },
  stage_blueprint_proposal: { label: '暂存', detail: '暂存蓝图方案', running: '正在起草蓝图方案', icon: 'write' },
  list_chapters: { label: '查看', detail: '列出故事章节', running: '正在查看章节目录', icon: 'read' },
  list_story_chapters: { label: '查看', detail: '列出故事章节', running: '正在查看章节目录', icon: 'read' },
  read_chapter: { label: '读取', detail: '读取章节正文', running: '正在读取章节正文', icon: 'read' },
  stage_chapter_draft_segment: { label: '起草', detail: '暂存章节正文片段', running: '正在起草章节片段', icon: 'write' },
  finalize_chapter_draft: { label: '定稿', detail: '合并整理章节草稿', running: '正在整理章节草稿', icon: 'write' },
  write_chapter: { label: '写入', detail: '写入章节正文', running: '正在准备章节写入', icon: 'write' },
  manage_chapter: { label: '管理', detail: '管理章节结构', running: '正在整理章节结构', icon: 'write' },
  stage_chapter_change: { label: '暂存', detail: '暂存章节修改提案', running: '正在整理章节修改', icon: 'write' },

  // Semantics, audits, commits & evidence
  analyze_chapter_semantics: { label: '分析', detail: '分析章节语义与人物引用', running: '正在分析章节语义', icon: 'read' },
  find_story_semantic_references: { label: '查找', detail: '查找故事语义引用', running: '正在查找语义引用', icon: 'search' },
  refactor_story_semantics: { label: '重构', detail: '应用语义批量重构', running: '正在准备语义重构', icon: 'write' },
  stage_semantic_refactor: { label: '暂存', detail: '暂存语义重构提案', running: '正在整理语义重构', icon: 'write' },
  list_story_audits: { label: '查看', detail: '查看连续性审校记录', running: '正在查看审校记录', icon: 'read' },
  list_story_findings: { label: '查看', detail: '查看审校问题清单', running: '正在查看问题清单', icon: 'read' },
  list_story_diagnostics: { label: '查看', detail: '查看项目一致性诊断', running: '正在查看一致性诊断', icon: 'read' },
  list_story_commits: { label: '查看', detail: '查看正典提交历史', running: '正在查看正典提交', icon: 'read' },
  diff_story_commit: { label: '对比', detail: '查看提交变更差异', running: '正在对比提交差异', icon: 'read' },
  create_story_audit: { label: '审校', detail: '创建连续性审校报告', running: '正在执行连续性审校', icon: 'write' },

  // Canon entities, materials, facts, threads, relations & time model
  list_entities: { label: '查看', detail: '查看角色与设定列表', running: '正在查看角色与设定', icon: 'read' },
  read_entity: { label: '读取', detail: '读取设定详情', running: '正在读取设定详情', icon: 'read' },
  list_story_entities: { label: '查看', detail: '列出故事设定实体', running: '正在查看设定实体', icon: 'read' },
  get_story_entity: { label: '读取', detail: '读取设定实体详情', running: '正在读取实体详情', icon: 'read' },
  get_material_schema: { label: '读取', detail: '读取设定表结构定义', running: '正在读取资料结构', icon: 'read' },
  get_material_detail: { label: '读取', detail: '读取故事资料详情', running: '正在读取资料详情', icon: 'read' },
  get_entity_resources: { label: '读取', detail: '读取角色资源账本', running: '正在读取资源账本', icon: 'read' },
  get_material_extension_properties: { label: '读取', detail: '读取资料扩展属性', running: '正在读取扩展属性', icon: 'read' },
  get_story_time_model: { label: '读取', detail: '读取故事时间线模型', running: '正在读取时间线模型', icon: 'read' },
  get_material_state_at_position: { label: '查看', detail: '查询某时间点资料状态', running: '正在查询时间点状态', icon: 'read' },
  query_story_state: { label: '查询', detail: '检索正典事实状态', running: '正在查询正典状态', icon: 'search' },
  trace_story_evidence: { label: '溯源', detail: '追踪事实来源证据', running: '正在追踪事实证据', icon: 'read' },
  analyze_story_change: { label: '分析', detail: '评估设定改动影响', running: '正在分析改动影响', icon: 'read' },
  validate_story_changeset: { label: '校验', detail: '校验设定变更集', running: '正在校验变更集', icon: 'read' },
  stage_story_changeset: { label: '暂存', detail: '暂存组合设定变更集', running: '正在整理设定变更集', icon: 'write' },
  list_story_relationships: { label: '查看', detail: '查看人物关系网络', running: '正在查看人物关系', icon: 'read' },
  list_story_relation_types: { label: '查看', detail: '查看可用关系类型', running: '正在查看关系类型', icon: 'read' },
  create_story_relation_type: { label: '新增', detail: '创建人物关系类型', running: '正在准备新增关系类型', icon: 'write' },
  create_material_extension_field: { label: '新增', detail: '创建资料扩展字段', running: '正在准备新增扩展字段', icon: 'write' },
  get_story_relationship: { label: '读取', detail: '读取人物关系详情', running: '正在读取关系详情', icon: 'read' },
  list_story_facts: { label: '查看', detail: '查看已登记事实列表', running: '正在查看事实列表', icon: 'read' },
  get_story_fact: { label: '读取', detail: '读取单条事实详情', running: '正在读取事实详情', icon: 'read' },
  list_story_threads: { label: '查看', detail: '查看伏笔与剧情线索', running: '正在查看伏笔线索', icon: 'read' },
  get_story_thread: { label: '读取', detail: '读取伏笔线索详情', running: '正在读取伏笔详情', icon: 'read' },
  get_story_graph: { label: '查看', detail: '读取故事关系图谱', running: '正在读取关系图谱', icon: 'read' },

  // Staging & applying story changes
  list_pending_proposals: { label: '查看', detail: '查看待审资料修改', running: '正在查看待审修改', icon: 'read' },
  apply_story_proposals: { label: '写入', detail: '采用暂存资料修改', running: '正在应用资料变更', icon: 'write' },
  reject_story_proposals: { label: '驳回', detail: '驳回暂存资料提案', running: '正在处理提案驳回', icon: 'write' },
  stage_entity_change: { label: '暂存', detail: '暂存角色/设定变更', running: '正在整理设定变更', icon: 'write' },
  write_entity_change: { label: '写入', detail: '修改角色/设定', running: '正在准备设定修改', icon: 'write' },
  stage_fact_change: { label: '暂存', detail: '暂存事实变更', running: '正在整理事实变更', icon: 'write' },
  write_fact_change: { label: '写入', detail: '修改事实记录', running: '正在准备事实修改', icon: 'write' },
  stage_relationship_change: { label: '暂存', detail: '暂存人物关系变更', running: '正在整理关系变更', icon: 'write' },
  write_relationship_change: { label: '写入', detail: '修改人物关系', running: '正在准备关系修改', icon: 'write' },
  stage_thread_change: { label: '暂存', detail: '暂存伏笔线索变更', running: '正在整理伏笔线索', icon: 'write' },
  write_thread_change: { label: '写入', detail: '修改伏笔线索', running: '正在准备伏笔修改', icon: 'write' },
  stage_material_change: { label: '暂存', detail: '暂存故事资料变更', running: '正在整理故事资料', icon: 'write' },
  write_material_change: { label: '写入', detail: '修改故事资料', running: '正在准备资料修改', icon: 'write' },
  stage_story_change: { label: '暂存', detail: '暂存正典资料提案', running: '正在整理资料提案', icon: 'write' },
  write_story_time_model: { label: '写入', detail: '更新故事时间线模型', running: '正在准备更新时间线', icon: 'write' },
  create_story_position: { label: '新增', detail: '创建故事时间节点', running: '正在准备创建时间节点', icon: 'write' },
  add_story_position_precedence: { label: '写入', detail: '添加时间节点先后关系', running: '正在准备时间先后关系', icon: 'write' },

  // Cards, narrative runs, setting candidates & delivery
  list_story_card_sets: { label: '查看', detail: '查看灵感卡片组', running: '正在查看卡片组', icon: 'read' },
  get_story_card_set: { label: '读取', detail: '读取卡片组详情', running: '正在读取卡片组', icon: 'read' },
  create_story_card_set: { label: '创建', detail: '创建剧情卡片组', running: '正在创建卡片组', icon: 'write' },
  update_story_card: { label: '更新', detail: '更新单张剧情卡片', running: '正在更新卡片内容', icon: 'write' },
  replace_story_card: { label: '替换', detail: '替换剧情卡片', running: '正在替换卡片内容', icon: 'write' },
  select_story_card: { label: '选择', detail: '选定剧情卡片方向', running: '正在确认卡片选择', icon: 'write' },
  discard_story_card_set: { label: '丢弃', detail: '丢弃卡片组', running: '正在丢弃卡片组', icon: 'write' },
  draw_cards: { label: '抽取', detail: '生成剧情方向卡片', running: '正在生成剧情卡片', icon: 'tool' },
  list_story_narrative_runs: { label: '查看', detail: '查看叙事生成记录', running: '正在查看生成记录', icon: 'read' },
  get_story_narrative_run: { label: '读取', detail: '读取叙事生成详情', running: '正在读取生成详情', icon: 'read' },
  create_story_narrative_run: { label: '启动', detail: '创建故事叙事任务', running: '正在启动叙事任务', icon: 'write' },
  run_story_narrative: { label: '运行', detail: '推进叙事生成流程', running: '正在推进叙事生成', icon: 'run' },
  list_story_setting_candidates: { label: '查看', detail: '查看待选设定候选', running: '正在查看设定候选', icon: 'read' },
  list_story_draft_candidates: { label: '查看', detail: '查看待选正文候选', running: '正在查看正文候选', icon: 'read' },
  create_story_setting_run: { label: '启动', detail: '创建设定拓展任务', running: '正在启动设定任务', icon: 'write' },
  stage_story_draft_candidate: { label: '暂存', detail: '暂存正文候选稿', running: '正在暂存正文候选', icon: 'write' },
  stage_story_setting_candidates: { label: '暂存', detail: '暂存设定候选列表', running: '正在暂存设定候选', icon: 'write' },
  list_story_deliveries: { label: '查看', detail: '查看交付稿列表', running: '正在查看交付稿列表', icon: 'read' },
  get_story_delivery: { label: '读取', detail: '读取交付稿详情', running: '正在读取交付稿', icon: 'read' },
  preview_story_delivery: { label: '预览', detail: '预览交付稿内容', running: '正在预览交付稿', icon: 'read' },
  create_story_delivery: { label: '交付', detail: '生成可导出的交付稿', running: '正在生成交付稿', icon: 'write' },
  compile_scene_style: { label: '编译', detail: '按场景编译文风规则', running: '正在编译场景文风', icon: 'read' },
  check_prose_style: { label: '检查', detail: '检测文风与 AI 腔指标', running: '正在检测文风指标', icon: 'read' },
  analyze_style_sample: { label: '分析', detail: '分析样本文风与节奏', running: '正在分析文风样本', icon: 'read' },
  stage_style_profile: { label: '提案', detail: '暂存文风配置提案', running: '正在暂存文风提案', icon: 'write' },

  // Author interaction
  ask_user_question: { label: '询问', detail: '向作者确认问题', running: '正在整理确认问题', icon: 'tool' },
  ask_story_direction: { label: '询问', detail: '征询剧情推进方向', running: '正在拟定剧情方向选项', icon: 'tool' },
};

const ACTION_PREFIXES: Array<[RegExp, string]> = [
  [/^(ask|answer)_/, '询问'],
  [/^request_/, '申请'],
  [/^(list|get|read|open|view)_/, '查看'],
  [/^(search|find|query|trace)_/, '检索'],
  [/^(preview|analyze|validate|inspect|review|diff)_/, '检查'],
  [/^stage_/, '暂存'],
  [/^(apply|write|create|update|save|finalize|add|refactor|manage|replace)_/, '写入'],
  [/^(delete|remove|discard|reject|forget)_/, '移除'],
  [/^(run|execute)_/, '执行'],
  [/^(select|draw)_/, '选择'],
];

const NOUN_TRANSLATIONS: Record<string, string> = {
  story: '故事',
  chapter: '章节',
  chapters: '章节',
  entity: '设定',
  entities: '设定',
  material: '资料',
  materials: '资料',
  fact: '事实',
  facts: '事实',
  relationship: '关系',
  relationships: '关系',
  relation: '关系',
  thread: '伏笔',
  threads: '伏笔',
  blueprint: '蓝图',
  proposal: '提案',
  proposals: '提案',
  card: '卡片',
  cards: '卡片',
  set: '集合',
  sets: '集合',
  candidate: '候选',
  candidates: '候选',
  draft: '草稿',
  segment: '片段',
  memory: '记忆',
  history: '历史',
  context: '上下文',
  delivery: '交付稿',
  deliveries: '交付稿',
  audit: '审校',
  audits: '审校',
  findings: '问题',
  diagnostics: '诊断',
  commit: '提交',
  commits: '提交',
  skill: '技能',
  skills: '技能',
  goal: '目标',
  file: '文件',
  files: '文件',
  document: '文档',
  position: '时间点',
  time: '时间线',
  model: '模型',
  graph: '图谱',
  rules: '规则',
  project: '项目',
  schema: '结构',
  detail: '详情',
  semantics: '语义',
  references: '引用',
  change: '变更',
  changeset: '变更集',
  narrative: '叙事',
  setting: '设定',
  runtime: '运行环境',
  state: '状态',
};

function translateFallbackTokens(toolName: string): { label: string; detail: string; icon: ToolChipIconKind } {
  const lower = toolName.trim().toLowerCase();
  if (lower.startsWith('mcp.')) {
    const segments = toolName.split('.').filter(Boolean);
    const cleaned = segments.slice(1).filter((part) => !/^[0-9a-f]{8,}$/i.test(part));
    const display = cleaned.join(' / ');
    return {
      label: '扩展',
      detail: display ? `外部工具 · ${display}` : '外部扩展工具',
      icon: 'tool',
    };
  }
  const action = ACTION_PREFIXES.find(([pattern]) => pattern.test(lower))?.[1] ?? '调用';
  const parts = lower.split(/[_.]+/).filter(Boolean);
  const bodyParts = parts.length > 1 ? parts.slice(1) : parts;
  const translated = bodyParts.map((token) => NOUN_TRANSLATIONS[token]).filter(Boolean);
  const detail = translated.length > 0 ? `${action}${translated.join('')}` : `${action}工具`;
  const icon: ToolChipIconKind = action === '检索' ? 'search' : action === '查看' ? 'read' : action === '写入' || action === '暂存' ? 'write' : action === '执行' ? 'run' : 'tool';
  return { label: action, detail, icon };
}

/** Return full Chinese label/detail/running metadata for any tool name. */
export function resolveToolLabel(toolName: string): ToolLabelEntry {
  const known = STORY_TOOL_LABELS[toolName];
  if (known) return known;
  const fallback = translateFallbackTokens(toolName);
  return {
    label: fallback.label,
    detail: fallback.detail,
    running: `正在${fallback.detail}`,
    icon: fallback.icon,
  };
}

/** Return a compact Chinese display title for a tool identifier. */
export function toolDisplayLabel(toolName: string): string {
  return resolveToolLabel(toolName).detail;
}
