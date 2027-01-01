import type { StoryCharacterProfileData } from '../../../services/story';

export const VOICE_FIELDS = [
  { id: 'speech_traits', label: '说话习惯', maxLength: 200 },
  { id: 'catchphrases', label: '口头禅', maxLength: undefined },
  { id: 'taboo_phrases', label: '禁用表达', maxLength: undefined },
  { id: 'dialogue_example', label: '典型对白', maxLength: 300 },
] as const;

export const CHARACTER_PROFILE_FIELDS = [
  { id: 'gender', label: '性别', maxLength: 80 },
  { id: 'appearance', label: '外貌', maxLength: 2000 },
  { id: 'personality', label: '性格', maxLength: 2000 },
  { id: 'preferences', label: '偏好', maxLength: 2000 },
  { id: 'goals', label: '目标', maxLength: 2000 },
  { id: 'background', label: '经历', maxLength: 4000 },
  ...VOICE_FIELDS,
] as const;

export type CharacterProfileDraft = Record<(typeof CHARACTER_PROFILE_FIELDS)[number]['id'], string>;

export function emptyCharacterProfileDraft(): CharacterProfileDraft {
  return {
    gender: '', appearance: '', personality: '', preferences: '', goals: '', background: '',
    speech_traits: '', catchphrases: '', taboo_phrases: '', dialogue_example: '',
  };
}

export function characterProfileToDraft(profile: StoryCharacterProfileData): CharacterProfileDraft {
  const draft = emptyCharacterProfileDraft();
  for (const field of CHARACTER_PROFILE_FIELDS) {
    const value = profile[field.id];
    draft[field.id] = Array.isArray(value) ? value.join('\n') : value ?? '';
  }
  return draft;
}

function phrases(value: string): string[] {
  return value.split(/\r?\n/).map(item => item.trim()).filter(Boolean);
}

export function phraseError(draft: CharacterProfileDraft, saved: StoryCharacterProfileData): string | null {
  for (const { id, label } of VOICE_FIELDS) {
    if (id !== 'catchphrases' && id !== 'taboo_phrases') continue;
    const values = phrases(draft[id]);
    if (values.length > 6 || values.some(item => [...item].length > 80)) return label + '最多 6 条，每条不超过 80 字。';
  }
  const current = characterProfileToDraft(saved);
  if (draft.catchphrases !== current.catchphrases || draft.taboo_phrases !== current.taboo_phrases) {
    const forbidden = new Set(phrases(draft.taboo_phrases));
    if (phrases(draft.catchphrases).some(item => forbidden.has(item))) return '口头禅和禁用表达不能重复。';
  }
  return null;
}

export function characterProfileFromDraft(draft: CharacterProfileDraft): StoryCharacterProfileData {
  const result: StoryCharacterProfileData = {};
  for (const { id } of CHARACTER_PROFILE_FIELDS) {
    const text = draft[id].trim();
    if (!text) continue;
    if (id === 'catchphrases' || id === 'taboo_phrases') result[id] = phrases(text);
    else result[id] = text;
  }
  return result;
}

export function sameCharacterProfileDraft(draft: CharacterProfileDraft, profile: StoryCharacterProfileData): boolean {
  return JSON.stringify(characterProfileFromDraft(draft)) === JSON.stringify(characterProfileFromDraft(characterProfileToDraft(profile)));
}
