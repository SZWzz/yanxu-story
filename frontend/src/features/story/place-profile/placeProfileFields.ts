export const PLACE_PROFILE_FIELDS = [
  { id: 'place_type', label: '地点类别', maxLength: 2000, placeholder: '例如港城、宗门驻地、遗迹或秘境' },
  { id: 'environment', label: '环境', maxLength: 2000, placeholder: '描述气候、地貌与日常环境' },
  { id: 'notable_features', label: '显著特征', maxLength: 2000, placeholder: '记录作者需要持续记住的地点特征' },
  { id: 'access_limits', label: '进入限制', maxLength: 2000, placeholder: '说明进入条件、危险或通行限制' },
] as const;

export type PlaceProfileDraft = Record<(typeof PLACE_PROFILE_FIELDS)[number]['id'], string>;
