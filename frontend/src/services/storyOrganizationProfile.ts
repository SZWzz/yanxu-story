import {
  fetchStoryProfile,
  patchStoryProfile,
  type StoryProfileRecord,
  type StoryProfileReadResult,
  type StoryProfileWriteResult,
} from './storyProfileTransport';

export type OrganizationProfileField = 'purpose' | 'structure' | 'operations';
export type StoryOrganizationProfileData = Partial<Record<OrganizationProfileField, string>>;
export type StoryOrganizationProfile = StoryProfileRecord<StoryOrganizationProfileData>;
export type StoryOrganizationProfileResult = StoryProfileReadResult<StoryOrganizationProfileData>;
export type StoryOrganizationProfileWriteResult = StoryProfileWriteResult<StoryOrganizationProfileData>;

function organizationProfileFromPayload(payload: unknown): StoryOrganizationProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const value = payload as Partial<StoryOrganizationProfile>;
  if (
    typeof value.entity_id !== 'string'
    || typeof value.revision_id !== 'string'
    || !value.profile
    || typeof value.profile !== 'object'
    || Array.isArray(value.profile)
  ) return null;
  const keys: OrganizationProfileField[] = ['purpose', 'structure', 'operations'];
  for (const key of Object.keys(value.profile)) {
    if (!keys.includes(key as OrganizationProfileField) || typeof value.profile[key as OrganizationProfileField] !== 'string') return null;
  }
  return value as StoryOrganizationProfile;
}

export function fetchOrganizationProfile(projectId: string, entityId: string): Promise<StoryOrganizationProfileResult> {
  return fetchStoryProfile(
    projectId,
    entityId,
    'organization-profile',
    organizationProfileFromPayload,
    '组织档案响应格式无效',
  );
}

export function patchOrganizationProfile(
  projectId: string,
  entityId: string,
  profile: StoryOrganizationProfileData,
  expectedRevisionId: string,
): Promise<StoryOrganizationProfileWriteResult> {
  return patchStoryProfile(
    projectId,
    entityId,
    'organization-profile',
    profile,
    expectedRevisionId,
    organizationProfileFromPayload,
  );
}
