import { AUTHORIZATION_MODE_OPTIONS } from '../agent/AuthorizationModeControl';
import type {
  AgentApprovalMode,
  AgentAvatarColor,
  AgentResponseStyle,
  AgentSoulSections,
  SimulationRoleKind,
  VerifierDescriptor,
} from '../../services/simulations';

export type DialogTab = 'identity' | 'model' | 'capabilities' | 'context' | 'budget';

export const TAB_ITEMS: Array<{ id: DialogTab; label: string }> = [
  { id: 'identity', label: '身份与指令' },
  { id: 'model', label: '模型与参数' },
  { id: 'capabilities', label: '能力与权限' },
  { id: 'context', label: '资料与协作' },
  { id: 'budget', label: '用量与发言限制' },
];

export const ROLE_OPTIONS: Array<{ value: SimulationRoleKind; label: string; hint: string }> = [
  { value: 'analyst', label: '审校分析', hint: '核对设定、时间线与逻辑自洽' },
  { value: 'critic', label: '节奏编辑', hint: '评估冲突密度、钩子与商业节奏' },
  { value: 'character', label: '角色扮演', hint: '从指定人物的视角出发，只谈人物知道的事' },
  { value: 'director', label: '导演裁判', hint: '安排发言顺序，整理场景节拍' },
];

export const COLOR_OPTIONS: Array<{ value: AgentAvatarColor; label: string; swatch: string }> = [
  { value: 'accent', label: '靛蓝', swatch: 'bg-accent text-accent-foreground' },
  { value: 'neutral', label: '石墨', swatch: 'bg-hover-2 text-ink' },
  { value: 'orange', label: '琥珀', swatch: 'bg-orange-tint text-orange' },
  { value: 'green', label: '翡翠', swatch: 'bg-green-tint text-green' },
  { value: 'red', label: '绯红', swatch: 'bg-red-tint text-red' },
];

export const STYLE_OPTIONS: Array<{ value: AgentResponseStyle; label: string }> = [
  { value: 'default', label: '默认' },
  { value: 'concise', label: '简洁直接' },
  { value: 'detailed', label: '细致推敲' },
  { value: 'critical', label: '批判审校' },
  { value: 'creative', label: '创意发散' },
];

export const REASONING_OPTIONS = [
  { value: '', label: '沿用模型服务的默认设置' },
  { value: 'none', label: '关闭 / 无' },
  { value: 'enabled', label: '开启思考模式' },
  { value: 'minimal', label: '极低 (minimal)' },
  { value: 'low', label: '低 (low)' },
  { value: 'medium', label: '中 (medium)' },
  { value: 'high', label: '高 (high)' },
  { value: 'xhigh', label: '极高 (xhigh)' },
  { value: 'max', label: '最大 (max)' },
];

export const FALLBACK_TOOLS: Array<{ id: string; label: string; description: string }> = [
  { id: 'read_chapters', label: '读取章节正文', description: '允许查看项目章节内容与摘要（只读）。' },
  { id: 'read_story_entities', label: '查阅人物和故事设定', description: '允许查询角色、势力、地点与世界观档案（只读）。' },
  { id: 'read_blueprint', label: '读取全书与章节蓝图', description: '允许查阅大纲、卷目标与场景节拍（只读）。' },
  { id: 'check_continuity', label: '连续性与冲突检查', description: '核查时间线、信息披露、角色认知一致性，以及章末回顾与章节衔接。' },
  { id: 'blind_reader_review', label: '首发盲读审稿', description: '只读到当前章节，从五个角度反馈阅读感受，不查看大纲、设定和后文。' },
  { id: 'blackboard_post', label: '发布共享黑板条目', description: '在群聊协作时把结论写入共享黑板供其他成员引用。' },
  { id: 'propose_story_changes', label: '提交故事资料待审提案', description: '允许将讨论结论暂存为故事资料候选提案（需作者在版本管理采用后才生效）。' },
  { id: 'propose_blueprint_changes', label: '提交蓝图待审提案', description: '允许将讨论结论暂存为全书或章节蓝图候选提案（需作者采用后才生效）。' },
];

export const FALLBACK_APPROVAL_MODES: Array<{ id: AgentApprovalMode; label: string; description: string }> = [
  { id: 'inherit', label: '沿用默认', description: '跟随当前会话的默认授权模式。' },
  ...AUTHORIZATION_MODE_OPTIONS.map(({ id, label, hint }) => ({ id, label, description: hint })),
];

export const FALLBACK_VERIFIERS: VerifierDescriptor[] = [
  { id: 'non_empty', label: '检查空白回复', description: '确保输出不是空白文本。' },
  { id: 'json_valid', label: '检查 JSON 格式', description: '适合需要以 JSON 对象保存或处理回复的任务。' },
  { id: 'no_forbidden_terms', label: '文风禁忌词检查', description: '按项目文风卡的禁忌词列表检查输出。' },
  { id: 'pov_leak_guard', label: '检查角色是否说漏了秘密', description: '检查角色发言是否意外泄露未授权信息。' },
  { id: 'continuity_refs', label: '引用依据提示', description: '检查审校输出是否包含章节/设定引用。' },
];

export const SOUL_FIELD_META: Array<{ key: keyof AgentSoulSections; label: string; placeholder: string; rows: number }> = [
  { key: 'mission', label: '职责目标', placeholder: '它负责解决哪类写作、审校或推演问题？', rows: 2 },
  { key: 'constraints', label: '硬性禁忌', placeholder: '每行一条，例如：沿用已确认的设定，不透露视角人物还不知道的事', rows: 2 },
  { key: 'tone', label: '语气与表达', placeholder: '例如：冷峻客观、直击要害、少说客套', rows: 1 },
  { key: 'output_format', label: '输出格式', placeholder: '例如：按【严重/中等/提示】分级输出', rows: 1 },
  { key: 'examples', label: '示范片段（可选）', placeholder: '贴一段你期望的回复风格示例', rows: 2 },
];
