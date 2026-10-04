export const WORLD_PROFILE_FIELDS = [
  { id: 'era_context', label: '时代背景', maxLength: 2000, placeholder: '概括故事发生的时代与整体背景' },
  { id: 'geography', label: '地理格局', maxLength: 2000, placeholder: '描述主要区域、疆域分布与地理特征' },
  { id: 'society', label: '文明与社会', maxLength: 2000, placeholder: '描述文明形态、制度与社会结构' },
] as const;

export type WorldProfileDraft = Record<(typeof WORLD_PROFILE_FIELDS)[number]['id'], string>;
