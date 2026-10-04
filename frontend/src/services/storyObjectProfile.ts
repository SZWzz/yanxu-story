import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export type ObjectProfileField = 'category' | 'appearance_material' | 'function' | 'limits_cost';
export type StoryObjectProfileData = Partial<Record<ObjectProfileField, string>>;
export type StoryObjectProfile = StoryProfileRecord<StoryObjectProfileData>;
export type StoryObjectProfileResult = StoryProfileReadResult<StoryObjectProfileData>;
export type StoryObjectProfileWriteResult = StoryProfileWriteResult<StoryObjectProfileData>;

function objectProfileFromPayload(payload: unknown): StoryObjectProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryObjectProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const keys: ObjectProfileField[] = ['category', 'appearance_material', 'function', 'limits_cost'];
  for (const key of Object.keys(value.profile)) {
    if (!keys.includes(key as ObjectProfileField) || typeof value.profile[key as ObjectProfileField] !== 'string') return null;
  }
  return value as StoryObjectProfile;
}

export function fetchObjectProfile(projectId: string, entityId: string): Promise<StoryObjectProfileResult> {
  return fetchStoryProfile(projectId, entityId, 'object-profile', objectProfileFromPayload, '物件档案响应格式无效');
}

export function patchObjectProfile(
  projectId: string,
  entityId: string,
  profile: StoryObjectProfileData,
  expectedRevisionId: string,
): Promise<StoryObjectProfileWriteResult> {
  return patchStoryProfile(projectId, entityId, 'object-profile', profile, expectedRevisionId, objectProfileFromPayload);
}
