import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import * as retrievalService from '../../services/retrieval';
import type { LocalRagModelsStatus } from '../../services/retrieval';
import { ProviderGroup } from './SettingsProviderSection';
import { LocalRagModelManagerCard, LocalRagRuntimeControls, RetrievalGroup } from './SettingsRetrievalSection';

vi.mock('../../services/retrieval', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/retrieval')>();
  return {
    ...actual,
    fetchRetrievalSettings: vi.fn(async () => ({
      kind: 'ok' as const,
      settings: {
        scope: 'global',
        enabled: true,
        maxResults: 20,
        includeStoryData: true,
        retrievalMode: 'hybrid',
        indexScope: 'notes',
        cjkSupport: true,
        weights: { lexical: 0.4, dense: 0.4, graph: 0.2 },
      },
    })),
    fetchIndexStatus: vi.fn(async () => ({
      kind: 'ok' as const,
      status: {
        backend: 'fts',
        backendReason: null,
        phase: 'ready',
        readyDocuments: 1,
        dirtyDocuments: 0,
        chunkCount: 2,
        coverage: 1,
        refreshJobId: null,
      },
    })),
    fetchEmbeddingSettings: vi.fn(async () => ({
      kind: 'ok' as const,
      settings: {
        scope: 'global',
        provider: 'local-qwen3',
        baseUrl: '',
        model: 'Qwen/Qwen3-Embedding-0.6B',
        timeoutSeconds: 30,
        poolProviderId: '',
        hasApiKey: false,
        credentialSource: 'none' as const,
        status: 'ready',
        runtime: 'local-service',
        dimensions: 1024,
        secretStorage: 'none',
      },
    })),
    fetchRerankerSettings: vi.fn(async () => ({
      kind: 'ok' as const,
      settings: {
        scope: 'global',
        provider: 'local-qwen3',
        baseUrl: '',
        model: 'Qwen/Qwen3-Reranker-0.6B',
        timeoutSeconds: 30,
        poolProviderId: '',
        hasApiKey: false,
        credentialSource: 'none' as const,
        status: 'ready',
        runtime: 'local-service',
        secretStorage: 'none',
      },
    })),
    saveEmbeddingSettings: vi.fn(),
    saveRerankerSettings: vi.fn(),
    fetchLocalRagModels: vi.fn(),
    stopAllLocalRagModels: vi.fn(),
  };
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

function makeStatus(overrides: Partial<LocalRagModelsStatus['models']['embedding']> = {}): LocalRagModelsStatus {
  const base = {
    kind: 'embedding' as const,
    label: 'Qwen3 Embedding 0.6B',
    model: 'Qwen/Qwen3-Embedding-0.6B',
    format: 'GGUF Q4_K_M (INT4)',
    filename: 'Qwen3-Embedding-0.6B-q4_k_m.gguf',
    sizeBytes: 394704832,
    downloadedBytes: 0,
    progress: 0,
    status: 'not_downloaded' as const,
    downloaded: false,
    running: false,
    port: null,
    idleStopped: false,
    error: '',
    runtimeError: '',
    serviceBaseUrl: 'http://127.0.0.1:8080/v1',
  };
  return {
    engine: {
      available: true,
      message: '内置 llama-server 运行时已就绪。',
      binarySource: 'bundled',
      idleTimeoutSeconds: 900,
    },
    models: {
      embedding: { ...base, ...overrides },
      reranker: { ...base, kind: 'reranker', label: 'Qwen3 Reranker 0.6B', serviceBaseUrl: 'http://127.0.0.1:8000' },
    },
  };
}

describe('LocalRagModelManagerCard', () => {
  it('displays bundled runtime source, idle timeout, active port, and idle-stopped hint', () => {
    const { rerender } = render(
      <LocalRagModelManagerCard
        kind="embedding"
        status={makeStatus({ downloaded: true, status: 'downloaded', running: true, port: 49211 })}
        startingDownload={false}
        startingModel={false}
        stoppingModel={false}
        notice={null}
        onDownload={vi.fn()}
        onStart={vi.fn()}
        onStop={vi.fn()}
      />,
    );
    expect(screen.getByText(/使用随附程序/)).toBeTruthy();
    expect(screen.getByText(/空闲 15 分钟后自动释放内存/)).toBeTruthy();
    expect(screen.getByText(/127\.0\.0\.1:49211/)).toBeTruthy();

    rerender(
      <LocalRagModelManagerCard
        kind="embedding"
        status={makeStatus({ downloaded: true, status: 'downloaded', running: false, idleStopped: true })}
        startingDownload={false}
        startingModel={false}
        stoppingModel={false}
        notice={null}
        onDownload={vi.fn()}
        onStart={vi.fn()}
        onStop={vi.fn()}
      />,
    );
    expect(screen.getByText(/已自动释放内存/)).toBeTruthy();
  });

  it('triggers onImport when selecting a local GGUF file and displays error notices', () => {
    const onImport = vi.fn();
    render(
      <LocalRagModelManagerCard
        kind="embedding"
        status={makeStatus()}
        startingDownload={false}
        startingModel={false}
        stoppingModel={false}
        notice="导入失败：SHA-256 校验失败"
        onDownload={vi.fn()}
        onStart={vi.fn()}
        onStop={vi.fn()}
        onImport={onImport}
      />,
    );
    expect(screen.getByRole('button', { name: '导入本地 GGUF…' })).toBeTruthy();
    const input = screen.getByLabelText('选择本地向量 GGUF 文件') as HTMLInputElement;
    const file = new File(['gguf'], 'embedding.gguf', { type: 'application/octet-stream' });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onImport).toHaveBeenCalledWith('embedding', file);
    expect(screen.getByRole('alert').textContent).toContain('SHA-256 校验失败');
  });

  it('saves mirror preset, idle timeout, and triggers stop-all memory release', () => {
    const onSave = vi.fn();
    const onStopAll = vi.fn();
    render(
      <LocalRagRuntimeControls
        status={makeStatus({ downloaded: true, status: 'downloaded', running: true, port: 49211 })}
        onSave={onSave}
        onStopAll={onStopAll}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '国内镜像 (hf-mirror.com)' }));
    fireEvent.change(screen.getByLabelText('本地模型空闲多久后释放内存'), { target: { value: '1800' } });
    fireEvent.click(screen.getByRole('button', { name: '保存运行设置' }));
    expect(onSave).toHaveBeenCalledWith({
      hfEndpoint: 'https://hf-mirror.com',
      idleTimeoutSeconds: 1800,
    });
    fireEvent.click(screen.getByRole('button', { name: /释放模型内存/ }));
    expect(onStopAll).toHaveBeenCalledTimes(1);
  });

  it('renders runtime controls exactly once in RetrievalGroup and never inside ProviderGroup', async () => {
    vi.mocked(retrievalService.fetchLocalRagModels).mockResolvedValue({
      kind: 'ok',
      status: makeStatus(),
    });
    render(
      <div>
        <RetrievalGroup projectId="p1" />
        <ProviderGroup projectId="p1" kind="embedding" />
        <ProviderGroup projectId="p1" kind="reranker" />
      </div>,
    );
    const controls = await screen.findAllByTestId('local-rag-runtime-controls');
    expect(controls).toHaveLength(1);
  });

  it('does not poll local models when idle and polls every 1200ms while downloading', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.mocked(retrievalService.fetchLocalRagModels);
    fetchMock.mockResolvedValue({ kind: 'ok', status: makeStatus() });

    const { unmount } = render(<RetrievalGroup projectId="p1" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    const initialCalls = fetchMock.mock.calls.length;
    expect(initialCalls).toBe(1);
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(fetchMock.mock.calls.length).toBe(1);
    unmount();

    fetchMock.mockClear();
    fetchMock.mockResolvedValue({
      kind: 'ok',
      status: makeStatus({ status: 'downloading', progress: 0.4, downloadedBytes: 100 }),
    });
    render(<RetrievalGroup projectId="p1" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock.mock.calls.length).toBe(1);
    await act(async () => {
      vi.advanceTimersByTime(1250);
    });
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it('refreshes local model status after stop-all and stops the polling timer', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.mocked(retrievalService.fetchLocalRagModels);
    const stopMock = vi.mocked(retrievalService.stopAllLocalRagModels);
    fetchMock.mockResolvedValue({
      kind: 'ok',
      status: makeStatus({ downloaded: true, status: 'downloading', running: true, port: 49211 }),
    });
    stopMock.mockResolvedValue({
      kind: 'ok',
      status: makeStatus({ downloaded: true, status: 'not_downloaded', running: false, port: null }),
    });
    render(<RetrievalGroup projectId="p1" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      vi.advanceTimersByTime(1250);
    });
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2);
    const beforeStop = fetchMock.mock.calls.length;
    fetchMock.mockResolvedValue({
      kind: 'ok',
      status: makeStatus({ downloaded: true, status: 'not_downloaded', running: false, port: null }),
    });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /释放模型内存/ }));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(stopMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText('已释放全部本地模型内存。')).toBeTruthy();
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(fetchMock.mock.calls.length).toBeLessThanOrEqual(beforeStop + 1);
  });

  it('asks for inline confirmation before switching to local-qwen3 when model is not downloaded', async () => {
    vi.mocked(retrievalService.fetchEmbeddingSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: {
        scope: 'global',
        provider: 'builtin-local',
        baseUrl: '',
        model: 'bge-small-zh',
        timeoutSeconds: 30,
        poolProviderId: '',
        hasApiKey: false,
        credentialSource: 'none',
        status: 'ready',
        runtime: 'builtin',
        dimensions: 512,
        secretStorage: 'none',
      },
    });
    vi.mocked(retrievalService.fetchLocalRagModels).mockResolvedValue({
      kind: 'ok',
      status: makeStatus(),
    });
    vi.mocked(retrievalService.saveEmbeddingSettings).mockResolvedValue({
      kind: 'ok',
      settings: {
        scope: 'global',
        provider: 'local-qwen3',
        baseUrl: '',
        model: 'Qwen/Qwen3-Embedding-0.6B',
        timeoutSeconds: 30,
        poolProviderId: '',
        hasApiKey: false,
        credentialSource: 'none',
        status: 'ready',
        runtime: 'local-service',
        dimensions: 1024,
        secretStorage: 'none',
      },
    });
    render(<ProviderGroup projectId="p1" kind="embedding" />);
    const advBtn = await screen.findByRole('tab', { name: '高级' });
    fireEvent.click(advBtn);

    expect(retrievalService.saveEmbeddingSettings).not.toHaveBeenCalled();
    expect(await screen.findByText(/MB|MiB|GB/)).toBeTruthy();
    expect(screen.getByText(/内存/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '确认切换' }));
    await waitFor(() =>
      expect(retrievalService.saveEmbeddingSettings).toHaveBeenCalledWith('p1', { provider: 'local-qwen3' }),
    );
  });
});
