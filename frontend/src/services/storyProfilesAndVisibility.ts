import type {
  Failure,
  NotFound,
  Refused,
  StoryCharacterProfile,
  StoryCharacterProfileData,
  StoryCharacterProfileResult,
  StoryCharacterProfileWriteResult,
  StoryDisclosureRow,
  StoryRecordScope,
  StoryVisibilityGrantRow,
  StoryWorldRuleOwner,
  StoryWorldRuleOwnerResult,
  StoryWorldRuleOwnerWriteResult,
  StoryWorldRuleProfile,
  StoryWorldRuleProfileData,
  StoryWorldRuleProfileResult,
  StoryWorldRuleProfileWriteResult,
  Unauthorized,
  UnknownOutcome,
  WorldRuleProfileField,
  WriteResult,
} from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  isTransport,
  pageRowsOf,
  refusalCodeOf,
  refused,
  rowResult,
  send,
  storyQuery as query,
  unknownWriteOutcome,
} from './storyClient';

export type StoryVisibilityGrantsResult =
  | { kind: 'ok'; grants: StoryVisibilityGrantRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryDisclosuresResult =
  | { kind: 'ok'; disclosures: StoryDisclosureRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryRecordScopeResult = { kind: 'ok'; scope: StoryRecordScope } | NotFound | Unauthorized | Failure;

export async function fetchStoryVisibilityGrants(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryVisibilityGrantsResult> {
  const result = await send('GET', `${ENDPOINT}/visibility-grants?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryVisibilityGrantRow>(result.payload, 'grants');
  if (page === null) return { kind: 'failed', detail: 'visibility-grants 响应缺少列表或 has_more' };
  return { kind: 'ok', grants: page.rows, hasMore: page.hasMore };
}

export async function fetchStoryDisclosures(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryDisclosuresResult> {
  const result = await send('GET', `${ENDPOINT}/disclosures?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryDisclosureRow>(result.payload, 'disclosures');
  if (page === null) return { kind: 'failed', detail: 'disclosures 响应缺少列表或 has_more' };
  return { kind: 'ok', disclosures: page.rows, hasMore: page.hasMore };
}

function worldRuleOwnerFromPayload(payload: unknown): StoryWorldRuleOwner | null {
  if (!payload || typeof payload !== 'object') return null;
  const owner = payload as Partial<StoryWorldRuleOwner>;
  if (
    typeof owner.rule_id !== 'string' ||
    (owner.owner_world_id !== null && typeof owner.owner_world_id !== 'string') ||
    typeof owner.revision_id !== 'string'
  ) return null;
  if (owner.owner_world !== null && (
    typeof owner.owner_world !== 'object' || typeof owner.owner_world.id !== 'string' ||
    owner.owner_world.kind !== 'world' || typeof owner.owner_world.name !== 'string'
  )) return null;
  return owner as StoryWorldRuleOwner;
}

export async function fetchWorldRuleOwner(
  projectId: string,
  ruleId: string,
): Promise<StoryWorldRuleOwnerResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(ruleId)}/world-owner?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const owner = worldRuleOwnerFromPayload(result.payload);
  return owner ? { kind: 'ok', owner } : { kind: 'failed', detail: 'world-owner 响应格式无效' };
}

export async function patchWorldRuleOwner(
  projectId: string,
  ruleId: string,
  ownerWorldId: string | null,
  expectedRevisionId: string,
): Promise<StoryWorldRuleOwnerWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(ruleId)}/world-owner?${query(projectId, {})}`,
    { owner_world_id: ownerWorldId, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const owner = worldRuleOwnerFromPayload(result.payload);
  return owner ? { kind: 'ok', owner } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

function characterProfileFromPayload(payload: unknown): StoryCharacterProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const profile = payload as Partial<StoryCharacterProfile>;
  if (
    typeof profile.entity_id !== 'string' ||
    typeof profile.revision_id !== 'string' ||
    !profile.profile || typeof profile.profile !== 'object' || Array.isArray(profile.profile)
  ) return null;
  const keys = ['gender', 'appearance', 'personality', 'preferences', 'goals', 'background', 'speech_traits', 'dialogue_example'];
  for (const [key, value] of Object.entries(profile.profile)) {
    if (key === 'catchphrases' || key === 'taboo_phrases') {
      if (!Array.isArray(value) || value.length > 6 || !value.every(item => typeof item === 'string' && [...item].length <= 80)) return null;
    } else if (!keys.includes(key) || typeof value !== 'string') return null;
  }
  return profile as StoryCharacterProfile;
}

export async function fetchCharacterProfile(
  projectId: string,
  entityId: string,
): Promise<StoryCharacterProfileResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/profile?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const profile = characterProfileFromPayload(result.payload);
  return profile?.entity_id === entityId ? { kind: 'ok', profile } : { kind: 'failed', detail: '人物档案响应格式无效' };
}

export async function patchCharacterProfile(
  projectId: string,
  entityId: string,
  profile: StoryCharacterProfileData,
  expectedRevisionId: string,
): Promise<StoryCharacterProfileWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/profile?${query(projectId, {})}`,
    { profile, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const saved = characterProfileFromPayload(result.payload);
  return saved?.entity_id === entityId ? { kind: 'ok', profile: saved } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

function worldRuleProfileFromPayload(payload: unknown): StoryWorldRuleProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const profile = payload as Partial<StoryWorldRuleProfile>;
  if (
    typeof profile.entity_id !== 'string' ||
    typeof profile.revision_id !== 'string' ||
    !profile.profile || typeof profile.profile !== 'object' || Array.isArray(profile.profile)
  ) return null;
  const keys: WorldRuleProfileField[] = ['scope', 'conditions', 'effect', 'limits_exceptions'];
  for (const key of Object.keys(profile.profile)) {
    if (!keys.includes(key as WorldRuleProfileField) || typeof profile.profile[key as WorldRuleProfileField] !== 'string') return null;
  }
  return profile as StoryWorldRuleProfile;
}

export async function fetchWorldRuleProfile(
  projectId: string,
  entityId: string,
): Promise<StoryWorldRuleProfileResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/world-rule-profile?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const profile = worldRuleProfileFromPayload(result.payload);
  return profile ? { kind: 'ok', profile } : { kind: 'failed', detail: '世界规则设定响应格式无效' };
}

export async function patchWorldRuleProfile(
  projectId: string,
  entityId: string,
  profile: StoryWorldRuleProfileData,
  expectedRevisionId: string,
): Promise<StoryWorldRuleProfileWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/world-rule-profile?${query(projectId, {})}`,
    { profile, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) {
    const code = refusalCodeOf(result.payload);
    return code ? { ...refusal, code } : refusal;
  }
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const saved = worldRuleProfileFromPayload(result.payload);
  return saved ? { kind: 'ok', profile: saved } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

export async function createStoryDisclosure(
  projectId: string,
  args: Pick<StoryDisclosureRow, 'record_type' | 'record_id' | 'audience' | 'position_id'>,
): Promise<WriteResult<StoryDisclosureRow>> {
  const result = await send('POST', `${ENDPOINT}/disclosures?${query(projectId, {})}`, args);
  return rowResult<StoryDisclosureRow>(result, '披露');
}

export async function patchStoryDisclosure(
  projectId: string,
  disclosureId: string,
  patch: Partial<Pick<StoryDisclosureRow, 'record_type' | 'record_id' | 'audience' | 'position_id'>>,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
): Promise<WriteResult<StoryDisclosureRow>> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/disclosures/${encodeURIComponent(disclosureId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId, expected_updated_at: expectedUpdatedAt },
  );
  return rowResult<StoryDisclosureRow>(result, '披露');
}

export type StoryGrantWriteResult =
  | { kind: 'ok'; grant: StoryVisibilityGrantRow }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export async function addStoryVisibilityGrant(
  projectId: string,
  args: { recordType: string; recordId: string; entityId: string },
): Promise<StoryGrantWriteResult> {
  const result = await send('POST', `${ENDPOINT}/visibility-grants?${query(projectId, {})}`, {
    record_type: args.recordType,
    record_id: args.recordId,
    entity_id: args.entityId,
  });
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const grant = result.payload as Partial<StoryVisibilityGrantRow> | null;
  if (typeof grant?.id !== 'string') return { kind: 'failed', detail: 'visibility-grants 响应缺少 id' };
  return { kind: 'ok', grant: grant as StoryVisibilityGrantRow };
}

export async function removeStoryVisibilityGrant(
  projectId: string,
  grantId: string,
): Promise<StoryGrantWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/visibility-grants/${encodeURIComponent(grantId)}?${query(projectId, {})}`,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const grant = result.payload as Partial<StoryVisibilityGrantRow> | null;
  if (typeof grant?.id !== 'string') return { kind: 'failed', detail: 'visibility-grants 响应缺少 id' };
  return { kind: 'ok', grant: grant as StoryVisibilityGrantRow };
}

export async function fetchStoryRecordScope(
  projectId: string,
  args: { recordType: string; recordId: string },
): Promise<StoryRecordScopeResult> {
  const result = await send('GET', `${ENDPOINT}/scope?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
  })}`);
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryRecordScope> | null;
  if (typeof payload?.record_id !== 'string') return { kind: 'failed', detail: 'scope 响应缺少 record_id' };
  return {
    kind: 'ok',
    scope: {
      ...(payload as StoryRecordScope),
      visibility: typeof payload.visibility === 'string' ? payload.visibility : '',
      pov_grant_count: typeof payload.pov_grant_count === 'number' ? payload.pov_grant_count : 0,
      evidence_state: typeof payload.evidence_state === 'string' ? payload.evidence_state : '',
      degraded: payload.degraded === true,
    },
  };
}
