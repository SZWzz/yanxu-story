import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { LocalRagModelsStatus } from '../../services/retrieval';
import { LocalRagModelManagerCard } from './SettingsRetrievalSection';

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
    expect(screen.getByText(/内置运行时/)).toBeTruthy();
    expect(screen.getByText(/空闲 15 分钟自动卸载/)).toBeTruthy();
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
    expect(screen.getByText(/空闲已自动卸载/)).toBeTruthy();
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
});
