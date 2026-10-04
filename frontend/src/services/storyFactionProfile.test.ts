import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchFactionProfile, patchFactionProfile } from './storyFactionProfile';

const PROFILE = {
  entity_id: 'faction/one',
  profile: { stance: '反对灵脉垄断', goals: '开放九州灵脉' },
  revision_id: 'rev_faction_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('faction profile service', () => {
  it('loads the validated profile from the project-scoped faction endpoint', async () => {
    respond(200, PROFILE);
    await expect(fetchFactionProfile('alpha', 'faction/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/faction%2Fone/faction-profile?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends the profile and selected entity revision', async () => {
    respond(200, PROFILE);
    await expect(patchFactionProfile('alpha', 'faction/one', PROFILE.profile, 'rev_faction_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/faction%2Fone/faction-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_faction_0' }),
      }),
    );
  });
});
