const EXPERT_TITLES = new Map([
  ['expert-structure', '故事架构师'],
  ['expert-character', '人物心理专家'],
  ['expert-plot', '剧情推演专家'],
  ['expert-continuity', '连贯性审校'],
  ['expert-suspense', '伏笔与悬念专家'],
  ['expert-style', '文学编辑'],
  ['expert-deai', '去 AI 味专家'],
  ['expert-style-consistency', '文风一致性检查专家'],
  ['expert-reader', '读者体验专家'],
  ['expert-world', '世界观顾问'],
]);

// Project and plugin skills can shadow a built-in with the same identifier.
export function builtinExpertTitle(skill: { name: string; source: string }) {
  return skill.source === 'builtin' ? EXPERT_TITLES.get(skill.name) : undefined;
}

export function skillTitle(skill: { name: string; source: string }) {
  return builtinExpertTitle(skill) ?? skill.name;
}
