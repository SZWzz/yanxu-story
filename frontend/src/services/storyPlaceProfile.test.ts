import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPlaceProfile, patchPlaceProfile } from './storyPlaceProfile';

const PROFILE = {
  entity_id: 'location/one',
  profile: { place_type: '灯塔', environment: '常年海雾' },
  revision_id: 'rev_place_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('place profile service', () => {
  it('loads the validated profile through the project-scoped endpoint', async () => {
    respond(200, PROFILE);
    await expect(fetchPlaceProfile('alpha', 'location/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/location%2Fone/place-profile?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends place fields and the selected entity revision', async () => {
    respond(200, PROFILE);
    await expect(patchPlaceProfile('alpha', 'location/one', PROFILE.profile, 'rev_place_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/location%2Fone/place-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_place_0' }),
      }),
    );
  });
});
