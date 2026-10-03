import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  runRetrievalTrial,
  fetchAgenticRagSettings,
  fetchEmbeddingSettings,
  fetchRerankerSettings,
  fetchRetrievalSettings,
  fetchStoryProject,
  fetchProviderModels,
  fetchProviderOptions,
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
  saveAgenticRagSettings: vi.fn(),
  fetchProviderModels: vi.fn(),
  fetchProviderOptions: vi.fn(),
  fetchStoryProject: vi.fn(),
  saveStoryProject: vi.fn(),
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
  vi.mocked(fetchStoryProject).mockResolvedValue({ kind: 'ok', project });
  // 默认「存下了」：单个用例要用拒收时才覆盖它。
  vi.mocked(saveRetrievalSettings).mockResolvedValue({ kind: 'ok', settings: retrieval });
  vi.mocked(saveEmbeddingSettings).mockResolvedValue({ kind: 'ok', settings: embedding });
  vi.mocked(saveAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: agentic });
  vi.mocked(saveStoryProject).mockResolvedValue({ kind: 'ok', settings: project });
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

  it('draws the builtin embedding as read-only overridden fields, and switching saves the provider', async () => {
    mount();
    await openGroup('向量');
    await screen.findByText('storyide-local-hash-384');

    expect(screen.getByText('384')).toBeTruthy();
    expect(screen.getByText('密钥：不需要密钥。')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: '远程' }));
    await waitFor(() => expect(vi.mocked(saveEmbeddingSettings)).toHaveBeenCalledWith('alpha', { provider: 'remote' }));
  });

  it('shows the agentic context budget as read-only facts the server computed', async () => {
    mount();
    await openGroup('Agentic 检索');
    const budget = await screen.findByTestId('context-budget');

    expect(budget.textContent).toContain('32768');
    expect(budget.textContent).toContain('24576 tokens');
    expect(budget.textContent).toContain('73728 字');
    expect(screen.getByText(/openai-compatible 已配置/)).toBeTruthy();
    expect(screen.getByText(/最多检索轮数：2/)).toBeTruthy();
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
