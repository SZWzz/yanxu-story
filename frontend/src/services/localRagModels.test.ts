import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  fetchLocalRagModels,
  importLocalRagModelFile,
  startLocalRagModelDownload,
  startLocalRagModelService,
  stopAllLocalRagModels,
  stopLocalRagModelService,
  updateLocalRagRuntimeSettings,
} from './retrieval';

const status = {
  engine: { available: true, running_count: 1 },
  models: {
    embedding: { kind: 'embedding', status: 'downloading', progress: 0.75 },
    reranker: { kind: 'reranker', status: 'downloaded', running: true },
  },
};

afterEach(() => vi.unstubAllGlobals());

describe('local model operations through the retrieval service', () => {
  it.each([
    ['GET', '', fetchLocalRagModels],
    ['POST', '/embedding/download', () => startLocalRagModelDownload('embedding')],
    ['POST', '/reranker/start', () => startLocalRagModelService('reranker')],
    ['POST', '/embedding/stop', () => stopLocalRagModelService('embedding')],
    ['POST', '/stop-all', stopAllLocalRagModels],
    ['PATCH', '/runtime', () => updateLocalRagRuntimeSettings({ idleTimeoutSeconds: 0 })],
  ] as const)('%s /local-rag-models%s returns a parsed status', async (method, path, operation) => {
    const fetch = vi.fn().mockResolvedValue(Response.json(status));
    vi.stubGlobal('fetch', fetch);
    expect(await operation()).toMatchObject({
      kind: 'ok',
      status: {
        engine: { available: true, runningCount: 1 },
        models: { embedding: { progress: 0.75 }, reranker: { running: true } },
      },
    });
    expect(fetch).toHaveBeenCalledWith('/api/story/local-rag-models' + path, expect.objectContaining({
      method,
      credentials: 'same-origin',
      body: method === 'PATCH' ? JSON.stringify({ idle_timeout_seconds: 0 }) : undefined,
    }));
  });

  it('keeps file import multipart and uses the same status parser', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(status));
    vi.stubGlobal('fetch', fetch);
    const file = new File(['model'], 'embedding.gguf');
    expect(await importLocalRagModelFile('embedding', file)).toMatchObject({
      kind: 'ok', status: { engine: { runningCount: 1 } },
    });
    const [path, init] = fetch.mock.calls[0];
    expect(path).toBe('/api/story/local-rag-models/embedding/import');
    expect(init.body.get('file')).toBe(file);
  });

  it('distinguishes authentication, refused operations and malformed successes', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(new Response('', { status: 403 }))
      .mockResolvedValueOnce(Response.json({ detail: { message: '模型不可用' } }, { status: 409 }))
      .mockResolvedValueOnce(Response.json({ engine: status.engine, models: {} })));
    expect(await fetchLocalRagModels()).toEqual({ kind: 'unauthorized' });
    expect(await startLocalRagModelService('embedding')).toEqual({ kind: 'failed', detail: '模型不可用' });
    expect(await stopAllLocalRagModels()).toEqual({ kind: 'failed', detail: 'invalid model status' });
  });
});
