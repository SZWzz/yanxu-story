import type { StoryWorldRuleProfileData } from '../../../services/story';

export const WORLD_RULE_PROFILE_FIELDS = [
  { id: 'scope', label: '适用范围', maxLength: 2000, placeholder: '说明适用的世界、区域、对象或情形' },
  { id: 'conditions', label: '生效条件', maxLength: 2000, placeholder: '说明规则在什么条件下生效' },
  { id: 'effect', label: '规则效果', maxLength: 2000, placeholder: '说明规则生效后会产生什么影响' },
  { id: 'limits_exceptions', label: '限制与例外', maxLength: 2000, placeholder: '说明限制、边界以及例外情形' },
] as const;

export type WorldRuleProfileDraft = Record<(typeof WORLD_RULE_PROFILE_FIELDS)[number]['id'], string>;

export function emptyWorldRuleProfileDraft(): WorldRuleProfileDraft {
  return { scope: '', conditions: '', effect: '', limits_exceptions: '' };
}

export function worldRuleProfileToDraft(profile: StoryWorldRuleProfileData): WorldRuleProfileDraft {
  const draft = emptyWorldRuleProfileDraft();
  for (const field of WORLD_RULE_PROFILE_FIELDS) draft[field.id] = profile[field.id] ?? '';
  return draft;
}

export function worldRuleProfileFromDraft(draft: WorldRuleProfileDraft): StoryWorldRuleProfileData {
  return Object.fromEntries(
    WORLD_RULE_PROFILE_FIELDS
      .map(({ id }) => [id, draft[id].trim()] as const)
      .filter(([, value]) => value.length > 0),
  ) as StoryWorldRuleProfileData;
}

export function sameWorldRuleProfileDraft(
  draft: WorldRuleProfileDraft,
  profile: StoryWorldRuleProfileData,
): boolean {
  return JSON.stringify(worldRuleProfileFromDraft(draft)) === JSON.stringify(
    worldRuleProfileFromDraft(worldRuleProfileToDraft(profile)),
  );
}
