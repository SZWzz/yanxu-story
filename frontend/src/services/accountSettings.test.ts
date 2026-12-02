import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  EMPTY_ACCOUNT_SETTINGS,
  fetchAccountSettings,
  fetchVaultOwner,
  resolveSettingsConflict,
  saveAccountSettings,
  toWire,
} from './accountSettings';

const SNAPSHOT = {
  state: 'pending',
  account: 'usr_alice',
  revision: 4,
  pending: true,
  detail: '',
  settings: {
    'model.provider': 'typesafe',
    'model.model': 'deepseek-v4-pro',
    'model.timeout_seconds': 45,
  },
};

function stubFetch(status: number, payload: unknown) {
  const fetchMock = vi.fn(async () => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('account settings client', () => {
  it('maps the wire document into form values without inventing fields', async () => {
    stubFetch(200, SNAPSHOT);
    const result = await fetchAccountSettings();

    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.snapshot.state).toBe('pending');
    expect(result.snapshot.account).toBe('usr_alice');
    expect(result.snapshot.values.provider).toBe('typesafe');
    expect(result.snapshot.values.timeoutSeconds).toBe('45');
    expect(result.snapshot.values.contextWindow).toBe('');
  });

  it('treats an unknown sync state as unreadable instead of guessing', async () => {
    stubFetch(200, { ...SNAPSHOT, state: 'syncing' });
    expect((await fetchAccountSettings()).kind).toBe('unreachable');
  });

  it('sends only allow-listed, non-empty fields', async () => {
    const fetchMock = stubFetch(200, SNAPSHOT);
    await saveAccountSettings({
      ...EMPTY_ACCOUNT_SETTINGS,
      provider: 'typesafe',
      model: 'deepseek-v4-pro',
      timeoutSeconds: '30',
      apiKey: 'sk-should-never-travel',
    } as never);

    const [, init] = fetchMock.mock.calls[0] as unknown as [string, { body: string }];
    const body = JSON.parse(init.body);
    expect(body.settings).toEqual({
      'model.provider': 'typesafe',
      'model.model': 'deepseek-v4-pro',
      'model.timeout_seconds': 30,
    });
    expect(JSON.stringify(body)).not.toContain('sk-should-never-travel');
  });

  it('reports a refused payload instead of pretending it saved', async () => {
    stubFetch(422, { detail: { code: 'invalid_account_setting' } });
    expect(await saveAccountSettings({ model: 'x' })).toEqual({
      kind: 'refused',
      code: 'invalid_account_setting',
    });
  });

  it('surfaces 401 as unauthorized', async () => {
    stubFetch(401, { detail: 'Not authenticated' });
    expect((await saveAccountSettings({ model: 'x' })).kind).toBe('unauthorized');
  });

  it('posts a whole-side conflict choice', async () => {
    const fetchMock = stubFetch(200, { ...SNAPSHOT, state: 'synced', pending: false });
    await resolveSettingsConflict('remote');
    const call = fetchMock.mock.calls[0] as unknown as [string, { body: string }];
    expect(call[0]).toBe('/api/auth/identity/settings/resolve');
    expect(JSON.parse(call[1].body)).toEqual({ choice: 'remote' });
  });

  it('reads the vault owner and tolerates an unreachable engine', async () => {
    stubFetch(200, { bound: true, user_id: 'usr_alice', bound_at: '2026-12-01T00:00:00+00:00', source: 'first_sign_in' });
    expect(await fetchVaultOwner()).toEqual({
      bound: true,
      userId: 'usr_alice',
      boundAt: '2026-12-01T00:00:00+00:00',
      source: 'first_sign_in',
    });

    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new Error('offline');
    }));
    expect(await fetchVaultOwner()).toBeNull();
  });

  it('drops empty drafts instead of sending them as changes', () => {
    expect(toWire({ provider: '', model: '  ', timeoutSeconds: '' })).toEqual({});
    expect(toWire({ timeoutSeconds: 'not-a-number' })).toEqual({});
  });
});
