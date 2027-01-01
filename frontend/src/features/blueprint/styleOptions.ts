export const POV_DISTANCE_OPTIONS = [
  { id: 'unspecified', label: '未指定（跟随章节/对话要求）' },
  { id: 'close_third', label: '贴身第三人称限知（禁止全知跳视角）' },
  { id: 'first_person', label: '第一人称限知（仅写“我”所感）' },
  { id: 'omniscient', label: '节制全知视角（切换须分段）' },
];

export const SENTENCE_RHYTHM_OPTIONS = [
  { id: 'unspecified', label: '默认自然节奏' },
  { id: 'action_short', label: '短句动作推动（少形容词）' },
  { id: 'balanced', label: '张弛交替（长短句错落）' },
  { id: 'atmospheric_long', label: '氛围细描（感官与时间质感）' },
  { id: 'dialogue_driven', label: '对白主导（靠话锋与停顿推进）' },
];

export const SCENE_TYPE_OPTIONS = [
  { id: 'auto', label: '随章节标签切换（打斗/对峙/日常）' },
  { id: 'confrontation', label: '对峙戏' },
  { id: 'action', label: '打斗/突围' },
  { id: 'daily', label: '日常/过渡' },
  { id: 'investigation', label: '探案/查验' },
  { id: 'general', label: '常规叙事' },
];

export const ANTI_AI_OPTIONS = [
  { id: 'strict', label: '严格（禁用“不禁/仿佛/空气凝固”等）' },
  { id: 'standard', label: '标准（禁用高频模板腔）' },
  { id: 'off', label: '关闭' },
];

const labels: Record<string, { id: string; label: string }[]> = {
  pov_distance: POV_DISTANCE_OPTIONS, sentence_rhythm: SENTENCE_RHYTHM_OPTIONS,
  default_scene_type: SCENE_TYPE_OPTIONS, anti_ai_strictness: ANTI_AI_OPTIONS,
};

export function styleOptionLabel(field: string, value: unknown) {
  return Object.hasOwn(labels, field) ? labels[field].find(option => option.id === value)?.label ?? value : value;
}
