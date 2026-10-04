import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchWorldProfile, patchWorldProfile } from './storyWorldProfile';

const PROFILE = {
  entity_id: 'world/one',
  profile: { era_context: '灵气衰退时期', geography: '九州' },
  revision_id: 'rev_world_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('world profile service', () => {
  it('loads a validated profile from the project-scoped world endpoint', async () => {
    respond(200, PROFILE);

    await expect(fetchWorldProfile('alpha space', 'world/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/world%2Fone/world-profile?project_id=alpha%20space',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends only the world-profile draft and expected revision', async () => {
    respond(200, PROFILE);

    await expect(patchWorldProfile('alpha', 'world/one', PROFILE.profile, 'rev_world_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/world%2Fone/world-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_world_0' }),
      }),
    );
  });

  it('keeps revision conflict and unknown server outcome distinct', async () => {
    respond(409, { detail: { code: 'revision_conflict', message: '版本已变化' } });
    await expect(patchWorldProfile('alpha', 'world/one', {}, 'old'))
      .resolves.toEqual({ kind: 'refused', code: 'revision_conflict', message: '版本已变化' });

    respond(503, { detail: { code: 'outcome_unknown', message: '结果未知' } });
    await expect(patchWorldProfile('alpha', 'world/one', {}, 'old'))
      .resolves.toEqual({ kind: 'unknown-outcome', detail: 'http_503' });
  });
});
