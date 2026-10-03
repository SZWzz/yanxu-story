import type { StoryCharacterProfileData } from '../../../services/story';

export const CHARACTER_PROFILE_FIELDS = [
  { id: 'gender', label: '性别', maxLength: 80 },
  { id: 'appearance', label: '外貌', maxLength: 2000 },
  { id: 'personality', label: '性格', maxLength: 2000 },
  { id: 'preferences', label: '偏好', maxLength: 2000 },
  { id: 'goals', label: '目标', maxLength: 2000 },
  { id: 'background', label: '经历', maxLength: 4000 },
] as const;

export type CharacterProfileDraft = Record<(typeof CHARACTER_PROFILE_FIELDS)[number]['id'], string>;

export function emptyCharacterProfileDraft(): CharacterProfileDraft {
  return {
    gender: '', appearance: '', personality: '', preferences: '', goals: '', background: '',
  };
}

export function characterProfileToDraft(profile: StoryCharacterProfileData): CharacterProfileDraft {
  const draft = emptyCharacterProfileDraft();
  for (const field of CHARACTER_PROFILE_FIELDS) draft[field.id] = profile[field.id] ?? '';
  return draft;
}

export function characterProfileFromDraft(draft: CharacterProfileDraft): StoryCharacterProfileData {
  return Object.fromEntries(
    CHARACTER_PROFILE_FIELDS
      .map(({ id }) => [id, draft[id].trim()] as const)
      .filter(([, value]) => value.length > 0),
  ) as StoryCharacterProfileData;
}

export function sameCharacterProfileDraft(draft: CharacterProfileDraft, profile: StoryCharacterProfileData): boolean {
  return JSON.stringify(characterProfileFromDraft(draft)) === JSON.stringify(characterProfileFromDraft(characterProfileToDraft(profile)));
}
