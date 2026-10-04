export const OBJECT_PROFILE_FIELDS = [
  { id: 'category', label: '物件类别', maxLength: 2000, placeholder: '例如钥匙、遗物、药剂或交通工具' },
  { id: 'appearance_material', label: '外观与材质', maxLength: 2000, placeholder: '描述外形、材质、标记与可辨认之处' },
  { id: 'function', label: '作用', maxLength: 2000, placeholder: '说明它能做什么，以及在故事中的用途' },
  { id: 'limits_cost', label: '限制与代价', maxLength: 2000, placeholder: '记录使用条件、副作用、损耗或其他限制' },
] as const;

export type ObjectProfileDraft = Record<(typeof OBJECT_PROFILE_FIELDS)[number]['id'], string>;
