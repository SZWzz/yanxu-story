import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchTermProfile, patchTermProfile } from './storyTermProfile';

const PROFILE = {
  entity_id: 'term/one',
  profile: { aliases: ['元气', '灵息'], domain: '修炼体系' },
  revision_id: 'rev_term_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('term profile service', () => {
  it('loads aliases as a structured list from the project-scoped endpoint', async () => {
    respond(200, PROFILE);
    await expect(fetchTermProfile('alpha', 'term/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/term%2Fone/term-profile?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends aliases and the selected entity revision', async () => {
    respond(200, PROFILE);
    await expect(patchTermProfile('alpha', 'term/one', PROFILE.profile, 'rev_term_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/term%2Fone/term-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_term_0' }),
      }),
    );
  });
});
