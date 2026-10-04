import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export type FactionProfileField = 'stance' | 'goals' | 'influence' | 'methods';
export type StoryFactionProfileData = Partial<Record<FactionProfileField, string>>;
export type StoryFactionProfile = StoryProfileRecord<StoryFactionProfileData>;
export type StoryFactionProfileResult = StoryProfileReadResult<StoryFactionProfileData>;
export type StoryFactionProfileWriteResult = StoryProfileWriteResult<StoryFactionProfileData>;

function factionProfileFromPayload(payload: unknown): StoryFactionProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryFactionProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const keys: FactionProfileField[] = ['stance', 'goals', 'influence', 'methods'];
  for (const key of Object.keys(value.profile)) {
    if (!keys.includes(key as FactionProfileField) || typeof value.profile[key as FactionProfileField] !== 'string') return null;
  }
  return value as StoryFactionProfile;
}

export function fetchFactionProfile(projectId: string, entityId: string): Promise<StoryFactionProfileResult> {
  return fetchStoryProfile(projectId, entityId, 'faction-profile', factionProfileFromPayload, '势力档案响应格式无效');
}

export function patchFactionProfile(
  projectId: string,
  entityId: string,
  profile: StoryFactionProfileData,
  expectedRevisionId: string,
): Promise<StoryFactionProfileWriteResult> {
  return patchStoryProfile(projectId, entityId, 'faction-profile', profile, expectedRevisionId, factionProfileFromPayload);
}
