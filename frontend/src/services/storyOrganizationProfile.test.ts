import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchOrganizationProfile, patchOrganizationProfile } from './storyOrganizationProfile';

const PROFILE = {
  entity_id: 'org/one',
  profile: { purpose: '守护王城', structure: '司主统领三处' },
  revision_id: 'rev_org_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('organization profile service', () => {
  it('loads validated fields from the project-scoped endpoint', async () => {
    respond(200, PROFILE);
    await expect(fetchOrganizationProfile('alpha', 'org/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/org%2Fone/organization-profile?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends only the profile draft and expected revision', async () => {
    respond(200, PROFILE);
    await expect(patchOrganizationProfile('alpha', 'org/one', PROFILE.profile, 'rev_org_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/org%2Fone/organization-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_org_0' }),
      }),
    );
  });
});
