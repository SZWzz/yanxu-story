import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  runRetrievalTrial,

  fetchAgenticRagModels,
  fetchAgenticRagSettings,
  fetchEmbeddingSettings,
  fetchIndexJob,
  fetchIndexStatus,
  fetchLocalRagModels,
  fetchRerankerSettings,
  fetchRetrievalSettings,
  fetchStoryProject,
  fetchProviderModels,
  fetchProviderOptions,
  requestIndexRefresh,
  runIndexJob,
  saveAgenticRagSettings,
  saveEmbeddingSettings,
  saveRetrievalSettings,
  saveStoryProject,
  type AgenticRagSettings,
  type EmbeddingSettings,
  type RetrievalSettings,
  type StoryProject,
} from '../../services/retrieval';
import { fetchModelSettings, type ModelSettings } from '../../services/settings';
import { useSettingsStore } from '../../state/settings';
import { useLayoutStore } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
import { SettingsPage } from './SettingsPage';

vi.mock('../../services/retrieval', () => ({
  runRetrievalTrial: vi.fn(),
  fetchRetrievalSettings: vi.fn(),
  saveRetrievalSettings: vi.fn(),
  fetchEmbeddingSettings: vi.fn(),
  saveEmbeddingSettings: vi.fn(),
  fetchRerankerSettings: vi.fn(),
  saveRerankerSettings: vi.fn(),
  fetchAgenticRagSettings: vi.fn(),
  fetchAgenticRagModels: vi.fn(),
  saveAgenticRagSettings: vi.fn(),
  fetchProviderModels: vi.fn(),
  fetchProviderOptions: vi.fn(),
  fetchStoryProject: vi.fn(),
  saveStoryProject: vi.fn(),
  fetchIndexStatus: vi.fn(),
  fetchLocalRagModels: vi.fn(),
  requestIndexRefresh: vi.fn(),
  fetchIndexJob: vi.fn(),
  runIndexJob: vi.fn(),
  cancelIndexJob: vi.fn(),
}));
vi.mock('../../services/settings', () => ({
  fetchModelSettings: vi.fn(),
  saveModelSettings: vi.fn(),
  testConnection: vi.fn(),
}));

const modelSettings: ModelSettings = {
  provider: 'offline',
  baseUrl: '',
  model: 'qwen2.5:14b',
  timeoutSeconds: 30,
  contextWindow: null,
  contextWindowSource: '',
  reasoningEffort: 'none',
  effectiveReasoningEffort: 'none',
  reasoningEffortFallback: null,
  reasoningEffortOptions: [{ value: 'none', label: 'none' }],
  hasApiKey: false,
  secretStorage: 'none',
  status: 'offline',
  scope: 'global',
};

const retrieval: RetrievalSettings = {
  scope: 'global', enabled: true, maxResults: 20, includeStoryData: true,
  retrievalMode: 'hybrid', indexScope: 'project_notes', cjkSupport: true,
  weights: { lexical: 0.45, dense: 0.35, graph: 0.2 },
};

const embedding: EmbeddingSettings = {
  scope: 'global', provider: 'builtin-local', baseUrl: '', model: 'storyide-local-hash-384',
  timeoutSeconds: 30, hasApiKey: false, status: 'ready', runtime: 'builtin',
  dimensions: 384, secretStorage: 'process-memory',
};

const agentic: AgenticRagSettings = {
  scope: 'global', role: 'agentic_rag', enabled: false, provider: 'offline', baseUrl: '', model: '',
  reasoningEffort: 'none', reasoningEffortOptions: [{ value: 'none', label: 'none' }],
  timeoutSeconds: 15, contextWindow: 32768, maxOutputTokens: 4096,
  effectiveInputTokens: 24576, effectiveOutputTokens: 4096, effectiveInputChars: 73728,
  contextWindowSource: '模型默认', hasApiKey: false, status: 'offline', secretStorage: 'process-memory',
  providerCredentials: { offline: { hasApiKey: false, secretStorage: '' }, 'openai-compatible': { hasApiKey: true, secretStorage: 'process-memory' } },
  maxRounds: 2,
};

const project: StoryProject = { id: 'default', name: '决裂之后的小说', description: '一封信。', isImplicit: false };

beforeEach(() => {
  vi.clearAllMocks();
  useSettingsStore.getState().reset();
  vi.mocked(fetchModelSettings).mockResolvedValue({ kind: 'ok', settings: modelSettings });
  vi.mocked(fetchProviderModels).mockResolvedValue({
    kind: 'ok',
    catalog: { status: 'succeeded', provider: 'offline', models: ['qwen2.5:14b'], source: 'builtin', metadataSource: 'unknown' },
  });
  vi.mocked(fetchProviderOptions).mockResolvedValue({
    kind: 'ok',
    providers: [{ id: 'offline', label: '离线', baseUrl: '', model: 'qwen2.5:14b' }],
  });
  vi.mocked(fetchRetrievalSettings).mockResolvedValue({ kind: 'ok', settings: retrieval });
  vi.mocked(fetchEmbeddingSettings).mockResolvedValue({ kind: 'ok', settings: embedding });
  vi.mocked(fetchRerankerSettings).mockResolvedValue({
    kind: 'ok',
    settings: { ...embedding, model: 'storyide-local-reranker' },
  });
  vi.mocked(fetchAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: agentic });
  vi.mocked(fetchAgenticRagModels).mockResolvedValue({
    kind: 'ok',
    catalog: {
      status: 'succeeded', provider: 'offline', models: [], source: 'builtin', metadataSource: 'unknown',
      modelMetadata: {},
    },
  });
  vi.mocked(fetchStoryProject).mockResolvedValue({ kind: 'ok', project });
  // 默认「存下了」：单个用例要用拒收时才覆盖它。
  vi.mocked(saveRetrievalSettings).mockResolvedValue({ kind: 'ok', settings: retrieval });
  vi.mocked(saveEmbeddingSettings).mockResolvedValue({ kind: 'ok', settings: embedding });
  vi.mocked(saveAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: agentic });
  vi.mocked(saveStoryProject).mockResolvedValue({ kind: 'ok', settings: project });
  vi.mocked(fetchIndexStatus).mockResolvedValue({
    kind: 'ok',
    status: {
      projectId: 'alpha', phase: 'dirty', backend: 'python',
      backendReason: 'import-ModuleNotFoundError', generationId: 'gen-1', indexRevision: 1,
      readyDocuments: 3, dirtyDocuments: 1, chunkCount: 12, coverage: 0.75, refreshJobId: null,
    },
  });
  vi.mocked(fetchLocalRagModels).mockResolvedValue({
    kind: 'ok',
    status: {
      engine: { available: false, message: 'llama.cpp unavailable' },
      models: {
        embedding: {
          kind: 'embedding', label: 'Qwen3 向量模型', model: 'Qwen3-Embedding-0.6B', format: 'GGUF Q4_K_M',
          filename: 'embedding.gguf', sizeBytes: 1, downloadedBytes: 0, progress: 0,
          status: 'not_downloaded', downloaded: false, running: false, error: '', runtimeError: '', serviceBaseUrl: '',
        },
        reranker: {
          kind: 'reranker', label: 'Qwen3 重排模型', model: 'Qwen3-Reranker-0.6B', format: 'GGUF Q4_K_M',
          filename: 'reranker.gguf', sizeBytes: 1, downloadedBytes: 0, progress: 0,
          status: 'not_downloaded', downloaded: false, running: false, error: '', runtimeError: '', serviceBaseUrl: '',
        },
      },
    },
  });
  vi.mocked(fetchIndexJob).mockResolvedValue({
    kind: 'ok',
    job: { projectId: 'alpha', jobId: 'job_1', status: 'succeeded', errorCode: null, errorMessage: null },
  });
});

function mount() {
  render(<SettingsPage projectId="alpha" projectName="决裂之后的小说" onClose={vi.fn()} />);
}

async function openGroup(label: string) {
  fireEvent.click(screen.getByRole('button', { name: label }));
}

describe('settings page', () => {
  it('has the seven groups and lands on the connection group', async () => {
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    for (const label of ['连接', '检索', '向量', '重排', 'Agentic 检索', '项目', '外观']) {
      expect(within(nav).getByRole('button', { name: label })).toBeTruthy();
    }
    await waitFor(() => expect(screen.getByTestId('settings-panel')).toBeTruthy());
  });

  it('saves a retrieval change and repeats the server’s own refusal', async () => {
    vi.mocked(saveRetrievalSettings).mockResolvedValueOnce({
      kind: 'refused', code: 'rag_weights_rejected', message: 'retrieval weights must be finite, non-negative, and not all zero',
    });
    mount();
    await openGroup('检索');
    await screen.findByLabelText('检索方式');

    fireEvent.click(screen.getByRole('switch', { name: '启用检索' }));
    await waitFor(() => expect(saveRetrievalSettings).toHaveBeenCalledWith('alpha', { enabled: false }));

    // 被拒不是「保存失败」一句话：服务端的原话与 code 都要在屏幕上。
    await waitFor(() => expect(screen.getByTestId('settings-group-notice').textContent).toContain('rag_weights_rejected'));
    expect(screen.getByTestId('settings-group-notice').textContent).toContain('not all zero');
  });

  it('runs a retrieval trial and reports what the server actually fetched', async () => {
    vi.mocked(runRetrievalTrial).mockResolvedValue({
      kind: 'ok',
      trial: {
        providerStatus: 'ready', retrievalMode: 'hybrid',
        reranker: { status: 'applied' }, index: { status: 'ready', chunkCount: 128 },
        trace: { mode: 'hybrid', status: 'ready' },
        manuscripts: { count: 3, sample: '雨落了三天，城门外的石阶被泡得发亮。' },
        storyRecords: { count: 2, samples: ['示例人物', '城北驿站'] },
        graphRecords: { count: 1, samples: ['示例人物 → 那封没有署名的信'] },
      },
    });
    mount();
    await openGroup('检索');
    await screen.findByLabelText('试跑用的一句话');

    fireEvent.change(screen.getByLabelText('试跑用的一句话'), { target: { value: '城北驿站' } });
    fireEvent.click(screen.getByRole('button', { name: '试跑' }));

    await waitFor(() => expect(runRetrievalTrial).toHaveBeenCalledWith('alpha', '城北驿站'));
    const result = await screen.findByTestId('retrieval-trial-result');
    expect(result.textContent).toContain('128 段');
    expect(result.textContent).toContain('已应用');
    expect(result.textContent).toContain('示例人物 · 城北驿站');
  });

  it('shows the index state on open and only refreshes after the author asks', async () => {
    vi.mocked(requestIndexRefresh).mockResolvedValue({
      kind: 'ok',
      job: { projectId: 'alpha', jobId: 'job_1', status: 'queued', errorCode: null, errorMessage: null },
    });
    vi.mocked(runIndexJob).mockResolvedValue({
      kind: 'ok',
      job: { projectId: 'alpha', jobId: 'job_1', status: 'succeeded', errorCode: null, errorMessage: null },
    });
    mount();
    await openGroup('检索');

    const panel = await screen.findByTestId('retrieval-index-status');
    expect(panel.textContent).toContain('基础模式');
    expect(panel.textContent).toContain('待刷新');
    // 打开这一组只读状态：不入队、不跑任务、不调模型。
    expect(requestIndexRefresh).not.toHaveBeenCalled();
    expect(runIndexJob).not.toHaveBeenCalled();
    expect(runRetrievalTrial).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '刷新索引' }));
    await waitFor(() => expect(requestIndexRefresh).toHaveBeenCalledWith(
      'alpha', expect.stringContaining('changed'), 'changed',
    ));
    await waitFor(() => expect(runIndexJob).toHaveBeenCalledWith('alpha', 'job_1'));
    expect(await screen.findByText(/刷新任务：已完成/)).toBeTruthy();
  });

  it('keeps a lost refresh receipt reconcilable instead of declaring the index ready', async () => {
    vi.mocked(requestIndexRefresh).mockResolvedValue({
      kind: 'ok',
      job: { projectId: 'alpha', jobId: 'job_7', status: 'queued', errorCode: null, errorMessage: null },
    });
    vi.mocked(runIndexJob).mockResolvedValue({ kind: 'failed', detail: 'network' });
    mount();
    await openGroup('检索');
    await screen.findByTestId('retrieval-index-status');

    fireEvent.click(screen.getByRole('button', { name: '刷新索引' }));

    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('network'));
    // 回执丢失：屏幕上留的是可核对的入口，不是「索引就绪」。
    expect(screen.getByRole('button', { name: '核对' })).toBeTruthy();
  });

  it('discards a late status response from a previous project', async () => {
    const alpha: { resolve: ((value: unknown) => void) | null } = { resolve: null };
    vi.mocked(fetchIndexStatus).mockImplementationOnce(
      () => new Promise((resolve) => { alpha.resolve = resolve as (value: unknown) => void; }) as never,
    );
    vi.mocked(fetchIndexStatus).mockResolvedValueOnce({
      kind: 'ok',
      status: {
        projectId: 'beta', phase: 'refreshing', backend: 'sqlite-vec', backendReason: null,
        generationId: 'gen-b', indexRevision: 4, readyDocuments: 9, dirtyDocuments: 0,
        chunkCount: 20, coverage: 1, refreshJobId: null,
      },
    });

    const view = render(<SettingsPage projectId="alpha" projectName="甲" onClose={vi.fn()} />);
    await openGroup('检索');
    view.rerender(<SettingsPage projectId="beta" projectName="乙" onClose={vi.fn()} />);
    await waitFor(() => expect(fetchIndexStatus).toHaveBeenCalledWith('beta'));
    await screen.findByTestId('retrieval-index-status');

    // 迟到的 alpha 响应现在才回来：不许覆盖 beta 的状态。
    alpha.resolve?.({ kind: 'ok', status: {
      projectId: 'alpha', phase: 'missing', backend: 'python', backendReason: 'import-ModuleNotFoundError',
      generationId: null, indexRevision: 0, readyDocuments: 0, dirtyDocuments: 0,
      chunkCount: 0, coverage: 0, refreshJobId: null,
    } });
    await waitFor(() => expect(
      screen.getByTestId('retrieval-index-status').textContent,
    ).toContain('已启用本地加速'));
  });

  it('draws the builtin embedding as read-only overridden fields, and switching saves the provider', async () => {
    mount();
    await openGroup('向量');
    await screen.findByText('storyide-local-hash-384');

    expect(screen.getByText('384')).toBeTruthy();
    expect(screen.getByText('密钥：不需要密钥。')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'API' }));
    await waitFor(() => expect(vi.mocked(saveEmbeddingSettings)).toHaveBeenCalledWith('alpha', { provider: 'openai-compatible' }));
  });

  it('shows the agentic context budget without internal diagnostics', async () => {
    mount();
    await openGroup('Agentic 检索');
    const budget = await screen.findByTestId('context-budget');

    expect((screen.getByLabelText('agentic context window override') as HTMLInputElement).value).toBe('32768');
    expect(budget.textContent).toContain('24576 tokens');
    expect(budget.textContent).toContain('73728 字');
    expect(budget.textContent).not.toContain('有效预算仍由服务端计算');
    expect(screen.queryByText('只读事实')).toBeNull();
    expect(screen.queryByText(/openai-compatible 已配置/)).toBeNull();
    expect(screen.queryByText(/最多检索轮数：2/)).toBeNull();
  });

  it('labels Zhipu model limits from official documentation', async () => {
    vi.mocked(fetchAgenticRagSettings).mockResolvedValue({
      kind: 'ok',
      settings: {
        ...agentic,
        provider: 'glm',
        model: 'glm-4.7-flash',
        contextWindow: 200000,
        maxOutputTokens: 131072,
        contextWindowSource: 'zhipu-docs',
      },
    });
    vi.mocked(fetchAgenticRagModels).mockResolvedValue({
      kind: 'ok',
      catalog: {
        status: 'succeeded', provider: 'glm', models: ['glm-4.7-flash'], source: 'remote', metadataSource: 'zhipu-docs',
        modelMetadata: {
          'glm-4.7-flash': {
            contextWindow: 200000,
            maxOutputTokens: 131072,
            contextWindowSource: 'zhipu-docs',
            metadataSource: 'zhipu-docs',
          },
        },
      },
    });

    mount();
    await openGroup('Agentic 检索');
    await waitFor(() => expect(screen.getByTestId('agentic-context-window-source').textContent).toBe('智谱官方文档'));
    expect((screen.getByLabelText('agentic context window override') as HTMLInputElement).value).toBe('200000');
    expect(screen.getByTestId('context-budget').textContent).toContain('131072');
  });

  it('lets Agentic retrieval switch GLM-4.7-Flash thinking mode independently', async () => {
    const glmAgentic = {
      ...agentic,
      provider: 'glm',
      baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
      model: 'glm-4.7-flash',
      reasoningEffort: 'none',
      reasoningEffortOptions: [
        { value: 'none', label: '关闭思考' },
        { value: 'enabled', label: '开启思考' },
      ],
      contextWindow: 200000,
      maxOutputTokens: 131072,
      contextWindowSource: 'zhipu-docs',
    } as AgenticRagSettings;
    vi.mocked(fetchAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: glmAgentic });
    vi.mocked(fetchAgenticRagModels).mockResolvedValue({
      kind: 'ok',
      catalog: {
        status: 'succeeded', provider: 'glm', models: ['glm-4.7-flash'], source: 'remote', metadataSource: 'zhipu-docs',
        modelMetadata: {},
        reasoningEffortOptionsByModel: {
          'glm-4.7-flash': [
            { value: 'none', label: '关闭思考' },
            { value: 'enabled', label: '开启思考' },
          ],
        },
      },
    });
    vi.mocked(saveAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: glmAgentic });

    mount();
    await openGroup('Agentic 检索');
    const thinking = await screen.findByLabelText('agentic thinking mode');

    fireEvent.change(thinking, { target: { value: 'enabled' } });

    await waitFor(() => expect(saveAgenticRagSettings).toHaveBeenCalledWith('alpha', { reasoningEffort: 'enabled' }));
  });

  it('renames the project through PUT /story/project, only when something changed', async () => {
    vi.mocked(saveStoryProject).mockResolvedValue({
      kind: 'ok', settings: { ...project, name: '雨夜的三封信' },
    });
    mount();
    await openGroup('项目');
    const name = await screen.findByLabelText('项目名字');

    const save = screen.getByRole('button', { name: '保存' });
    expect((save as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(name, { target: { value: '雨夜的三封信' } });
    expect((save as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(saveStoryProject).toHaveBeenCalledWith('alpha', {
      name: '雨夜的三封信', description: '一封信。',
    }));
  });

  it('drives theme and layout from the appearance group, including which side the writing area sits on', async () => {
    mount();
    await openGroup('外观');

    fireEvent.click(screen.getByRole('tab', { name: '深色' }));
    expect(useThemeStore.getState().theme).toBe('dark');

    fireEvent.click(screen.getByRole('switch', { name: '侧栏默认折叠' }));
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true);

    // 左右互换接的是 state/layout.ts 的 dockSide：点了就要真的换边并写进本地偏好。
    expect(useLayoutStore.getState().dockSide).toBe('right');
    fireEvent.click(screen.getByRole('tab', { name: '写作区在左' }));
    expect(useLayoutStore.getState().dockSide).toBe('left');
    fireEvent.click(screen.getByRole('tab', { name: '写作区在右' }));
    expect(useLayoutStore.getState().dockSide).toBe('right');

    useLayoutStore.getState().setSidebarCollapsed(false);
    useThemeStore.getState().setTheme('light');
  });
});
