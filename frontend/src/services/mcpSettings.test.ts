import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  deleteMcpServer, discoverMcpServer, fetchMcpServers, fetchProjectMcpBindings,
  saveMcpServer, saveProjectMcpBinding, type McpServerDraft,
} from './mcpSettings';

const recipe = {
  remote_name: 'read_counter',
  arguments: { slot: { from_argument: 'key' }, locale: { literal: '中文' } },
  applied_when: { field: 'complete', equals: true },
};
const binding = {
  remote_name: 'bump', effects: ['write' as const], execution_mode: 'sequential' as const,
  policy_revision: 'edition-2', verification: recipe,
};
const payload = { server_id: 'demo', enabled: true, bindings: [binding], expected_revision: 1 };
const grant = { ...payload, revision: 2, policy_revision: '1', updated_at: '2026-12-24' };
const server: McpServerDraft = {
  server_id: 'demo', transport: 'stdio', command: 'python', protocol: '2025-11-25', display_name: '演示', enabled: true,
};

function answer(body: unknown, status = 200) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

afterEach(() => vi.unstubAllGlobals());

describe('外部工具服务回执', () => {
  it('reads the complete verification rule from the project list and write result', async () => {
    answer({ project_id: 'alpha', servers: [grant] });
    const read = await fetchProjectMcpBindings('alpha');
    const saved = await saveProjectMcpBinding('alpha', payload);
    expect(read.kind === 'ok' && read.value.servers[0].bindings[0].verification).toEqual(recipe);
    expect(saved.kind === 'ok' && saved.value[0].bindings[0].verification).toEqual(recipe);
  });

  it('rejects wrong, repeated or malformed project rows and stale grants', async () => {
    for (const reply of [{ project_id: 'beta', servers: [grant] }, {}, { project_id: 'alpha', servers: [null] },
      { project_id: 'alpha', servers: [grant, grant] }, { project_id: 'alpha', servers: [{ ...grant, bindings: [{ ...binding, effects: [] }] }] }]) {
      answer(reply);
      expect((await fetchProjectMcpBindings('alpha')).kind).toBe('failed');
      expect((await saveProjectMcpBinding('alpha', payload)).kind).toBe('unknown');
    }
    for (const servers of [[], [{ ...grant, revision: 1 }], [{ ...grant, server_id: 'other' }],
      [{ ...grant, enabled: false }], [{ ...grant, bindings: [] }], [{ ...grant, bindings: [{ ...binding, verification: undefined }] }]]) {
      answer({ project_id: 'alpha', servers });
      expect((await saveProjectMcpBinding('alpha', payload)).kind).toBe('unknown');
    }
  });

  it('does not claim a partial catalog, another server or a missing delete receipt succeeded', async () => {
    answer({ servers: [null], store_revision: 4 });
    expect((await fetchMcpServers()).kind).toBe('failed');
    for (const body of [{}, { server_id: 'demo', complete: false, tools: [] },
      { server_id: 'other', complete: true, tools: [] }, { server_id: 'demo', complete: true, tools: [null] }]) {
      answer(body);
      expect((await discoverMcpServer('demo')).kind).toBe('failed');
    }
    answer({ ...server, server_id: 'other' });
    expect((await saveMcpServer(server)).kind).toBe('unknown');
    answer({ server_id: 'demo' });
    expect((await deleteMcpServer('demo', 1)).kind).toBe('unknown');
  });

  it('does not replace partially read settings with defaults or accept a different saved command', async () => {
    const summary = {
      ...server, env: { MODE: 'local' }, args: ['demo.py'], cwd: null, secret_env: [], secret_headers: [],
      url: null, inherit_default_environment: true, allow_loopback_http: false, limits: {}, secret_present: {},
      store_revision: 4, revision: 2,
    };
    answer({ store_revision: 4, servers: [summary] });
    expect((await fetchMcpServers()).kind).toBe('ok');
    for (const change of [{ env: undefined }, { env: { MODE: 3 } }, { args: [null] }, { secret_env: undefined },
      { secret_present: [] }, { store_revision: 3 }, { command: null }]) {
      answer({ store_revision: 4, servers: [{ ...summary, ...change }] });
      expect((await fetchMcpServers()).kind).toBe('failed');
    }
    for (const change of [{ command: 'other' }, { env: {} }, { args: [] }, { display_name: 'other' }]) {
      answer({ ...summary, ...change });
      expect((await saveMcpServer(summary, { expectedRevision: 3 })).kind).toBe('unknown');
    }
    answer(summary);
    expect((await saveMcpServer(summary, { expectedRevision: 3 })).kind).toBe('ok');
  });

  it('treats lost write receipts separately from a server refusal', async () => {
    answer({ detail: 'interrupted' }, 503);
    expect((await saveMcpServer(server)).kind).toBe('unknown');
    expect((await deleteMcpServer('demo', 1)).kind).toBe('unknown');
    expect((await saveProjectMcpBinding('alpha', payload)).kind).toBe('unknown');
    answer({ detail: '冲突' }, 409);
    expect((await saveMcpServer(server)).kind).toBe('refused');
  });
});
