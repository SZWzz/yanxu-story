export const FACTION_PROFILE_FIELDS = [
  { id: 'stance', label: '立场与主张', maxLength: 2000, placeholder: '说明势力支持、反对或倡导什么' },
  { id: 'goals', label: '目标', maxLength: 2000, placeholder: '描述近期行动目标与长期追求' },
  { id: 'influence', label: '影响范围', maxLength: 2000, placeholder: '说明势力主要活动或产生影响的区域与群体' },
  { id: 'methods', label: '行动方式', maxLength: 2000, placeholder: '描述势力通常如何推进主张与目标' },
] as const;

export type FactionProfileDraft = Record<(typeof FACTION_PROFILE_FIELDS)[number]['id'], string>;
