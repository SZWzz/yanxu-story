import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export interface StoryTermProfileData {
  aliases?: string[];
  domain?: string;
  usage_note?: string;
}
export type StoryTermProfile = StoryProfileRecord<StoryTermProfileData>;
export type StoryTermProfileResult = StoryProfileReadResult<StoryTermProfileData>;
export type StoryTermProfileWriteResult = StoryProfileWriteResult<StoryTermProfileData>;

function termProfileFromPayload(payload: unknown): StoryTermProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryTermProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const profile = value.profile as StoryTermProfileData;
  if (
    (profile.aliases !== undefined && (!Array.isArray(profile.aliases) || profile.aliases.some((alias) => typeof alias !== 'string')))
    || (profile.domain !== undefined && typeof profile.domain !== 'string')
    || (profile.usage_note !== undefined && typeof profile.usage_note !== 'string')
    || Object.keys(profile).some((key) => !['aliases', 'domain', 'usage_note'].includes(key))
  ) return null;
  return value as StoryTermProfile;
}

export function fetchTermProfile(projectId: string, entityId: string): Promise<StoryTermProfileResult> {
  return fetchStoryProfile(projectId, entityId, 'term-profile', termProfileFromPayload, '术语档案响应格式无效');
}

export function patchTermProfile(
  projectId: string,
  entityId: string,
  profile: StoryTermProfileData,
  expectedRevisionId: string,
): Promise<StoryTermProfileWriteResult> {
  return patchStoryProfile(projectId, entityId, 'term-profile', profile, expectedRevisionId, termProfileFromPayload);
}
