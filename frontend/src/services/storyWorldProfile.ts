import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export type WorldProfileField = 'era_context' | 'geography' | 'society';
export type StoryWorldProfileData = Partial<Record<WorldProfileField, string>>;
export type StoryWorldProfile = StoryProfileRecord<StoryWorldProfileData>;
export type StoryWorldProfileResult = StoryProfileReadResult<StoryWorldProfileData>;
export type StoryWorldProfileWriteResult = StoryProfileWriteResult<StoryWorldProfileData>;

function worldProfileFromPayload(payload: unknown): StoryWorldProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryWorldProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const keys: WorldProfileField[] = ['era_context', 'geography', 'society'];
  for (const key of Object.keys(value.profile)) {
    if (!keys.includes(key as WorldProfileField) || typeof value.profile[key as WorldProfileField] !== 'string') return null;
  }
  return value as StoryWorldProfile;
}

export function fetchWorldProfile(projectId: string, entityId: string): Promise<StoryWorldProfileResult> {
  return fetchStoryProfile(
    projectId,
    entityId,
    'world-profile',
    worldProfileFromPayload,
    '世界资料档案响应格式无效',
  );
}

export function patchWorldProfile(
  projectId: string,
  entityId: string,
  profile: StoryWorldProfileData,
  expectedRevisionId: string,
): Promise<StoryWorldProfileWriteResult> {
  return patchStoryProfile(
    projectId,
    entityId,
    'world-profile',
    profile,
    expectedRevisionId,
    worldProfileFromPayload,
  );
}
