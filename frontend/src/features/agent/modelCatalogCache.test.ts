import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchProviderModels } from '../../services/retrieval';
import {
  prefetchModelCatalog,
  readModelCatalogCache,
  requestModelCatalog,
  writeModelCatalogCache,
} from './modelCatalogCache';

vi.mock('../../services/retrieval', () => ({
  fetchProviderModels: vi.fn(),
}));

const catalog = {
  status: 'succeeded',
  provider: 'openai',
  models: ['gpt-x', 'gpt-y'],
  source: 'provider',
  metadataSource: 'provider',
  modelMetadata: {
    'gpt-x': {
      contextWindow: 128_000,
      maxOutputTokens: 16_384,
      contextWindowSource: 'provider',
      metadataSource: 'provider',
    },
  },
  reasoningEffortOptionsByModel: {
    'gpt-x': [{ value: 'none' }, { value: 'high' }],
  },
};

describe('model catalog cache', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.mocked(fetchProviderModels).mockReset();
  });

  it('keys the cache by base URL so a changed endpoint never reuses a stale catalog', () => {
    writeModelCatalogCache('alpha', 'openai', 'https://old.example/v1', catalog);
    expect(readModelCatalogCache('alpha', 'openai', 'https://old.example/v1')?.catalog.models)
      .toEqual(['gpt-x', 'gpt-y']);
    expect(readModelCatalogCache('alpha', 'openai', 'https://new.example/v1')).toBeNull();
  });

  it('keeps model metadata in the cached catalog', () => {
    writeModelCatalogCache('alpha', 'openai', 'https://api.example/v1', catalog);
    const cached = readModelCatalogCache('alpha', 'openai', 'https://api.example/v1');
    expect(cached?.catalog.modelMetadata?.['gpt-x']).toEqual(catalog.modelMetadata['gpt-x']);
  });

  it('deduplicates concurrent catalog requests and writes the result to the cache', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof fetchProviderModels>>) => void;
    vi.mocked(fetchProviderModels).mockReturnValue(new Promise((done) => { resolve = done; }));

    const first = requestModelCatalog('alpha', 'openai', 'https://api.example/v1');
    const second = requestModelCatalog('alpha', 'openai', 'https://api.example/v1');
    expect(fetchProviderModels).toHaveBeenCalledTimes(1);
    resolve({ kind: 'ok', catalog });
    await expect(first).resolves.toEqual({ kind: 'ok', catalog });
    await expect(second).resolves.toEqual({ kind: 'ok', catalog });
    expect(readModelCatalogCache('alpha', 'openai', 'https://api.example/v1')?.catalog.models)
      .toEqual(['gpt-x', 'gpt-y']);
  });

  it('prefetches a missing catalog but skips a fresh cache', async () => {
    vi.mocked(fetchProviderModels).mockResolvedValue({ kind: 'ok', catalog });
    prefetchModelCatalog('alpha', 'openai', 'https://api.example/v1');
    await vi.waitFor(() => expect(fetchProviderModels).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(readModelCatalogCache('alpha', 'openai', 'https://api.example/v1')).not.toBeNull());

    prefetchModelCatalog('alpha', 'openai', 'https://api.example/v1');
    expect(fetchProviderModels).toHaveBeenCalledTimes(1);
  });
});
