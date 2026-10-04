import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchObjectProfile, patchObjectProfile } from './storyObjectProfile';

const PROFILE = {
  entity_id: 'item/one',
  profile: { category: '钥匙', appearance_material: '黄铜制成', function: '开启旧港仓库', limits_cost: '每次使用会留下蓝色锈痕' },
  revision_id: 'rev_object_1',
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('object profile service', () => {
  it('loads object-specific fields through the project-scoped endpoint', async () => {
    respond(200, PROFILE);
    await expect(fetchObjectProfile('alpha', 'item/one')).resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/item%2Fone/object-profile?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('sends object fields and the selected entity revision', async () => {
    respond(200, PROFILE);
    await expect(patchObjectProfile('alpha', 'item/one', PROFILE.profile, 'rev_object_0'))
      .resolves.toEqual({ kind: 'ok', profile: PROFILE });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/entities/item%2Fone/object-profile?project_id=alpha',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ profile: PROFILE.profile, expected_revision_id: 'rev_object_0' }),
      }),
    );
  });
});
