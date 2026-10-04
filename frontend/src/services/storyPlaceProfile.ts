import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export type PlaceProfileField = 'place_type' | 'environment' | 'notable_features' | 'access_limits';
export type StoryPlaceProfileData = Partial<Record<PlaceProfileField, string>>;
export type StoryPlaceProfile = StoryProfileRecord<StoryPlaceProfileData>;
export type StoryPlaceProfileResult = StoryProfileReadResult<StoryPlaceProfileData>;
export type StoryPlaceProfileWriteResult = StoryProfileWriteResult<StoryPlaceProfileData>;

function placeProfileFromPayload(payload: unknown): StoryPlaceProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryPlaceProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const keys: PlaceProfileField[] = ['place_type', 'environment', 'notable_features', 'access_limits'];
  for (const key of Object.keys(value.profile)) {
    if (!keys.includes(key as PlaceProfileField) || typeof value.profile[key as PlaceProfileField] !== 'string') return null;
  }
  return value as StoryPlaceProfile;
}

export function fetchPlaceProfile(projectId: string, entityId: string): Promise<StoryPlaceProfileResult> {
  return fetchStoryProfile(projectId, entityId, 'place-profile', placeProfileFromPayload, '地点档案响应格式无效');
}

export function patchPlaceProfile(
  projectId: string,
  entityId: string,
  profile: StoryPlaceProfileData,
  expectedRevisionId: string,
): Promise<StoryPlaceProfileWriteResult> {
  return patchStoryProfile(projectId, entityId, 'place-profile', profile, expectedRevisionId, placeProfileFromPayload);
}
