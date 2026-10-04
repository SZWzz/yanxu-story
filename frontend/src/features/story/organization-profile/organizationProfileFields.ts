export const ORGANIZATION_PROFILE_FIELDS = [
  { id: 'purpose', label: '宗旨', maxLength: 2000, placeholder: '组织长期希望守护、维护或实现什么' },
  { id: 'structure', label: '组织结构', maxLength: 2000, placeholder: '描述正式层级、部门与决策方式；成员资料通过关系登记' },
  { id: 'operations', label: '运作方式', maxLength: 2000, placeholder: '描述组织如何日常运作、协调与行动' },
] as const;

export type OrganizationProfileDraft = Record<(typeof ORGANIZATION_PROFILE_FIELDS)[number]['id'], string>;
