import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AgenticGroup } from './SettingsAgenticGroup';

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
  fetchSemanticRoutingSettings,
  fetchStoryProject,
  fetchProviderModels,
  fetchProviderOptions,
  requestIndexRefresh,
  runIndexJob,
  saveAgenticRagSettings,
  saveEmbeddingSettings,
  saveRetrievalSettings,
  saveStoryProject,
  saveSemanticRoutingSettings,
  type AgenticRagSettings,
  type EmbeddingSettings,
  type RetrievalSettings,
  type SemanticRoutingSettings,
  type StoryProject,
} from '../../services/retrieval';
import { fetchModelSettings, type ModelSettings } from '../../services/settings';
import { fetchSettingsSkills } from '../../services/skills';
import { fetchWordCount, saveWordCountTarget } from '../../services/delivery';
import { useSettingsStore } from '../../state/settings';
import { useLayoutStore } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
import { SettingsPage } from './SettingsPage';

vi.mock('../../services/simulations', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/simulations')>();
  return {
    ...actual,
    fetchProvidersPool: vi.fn().mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        default_provider: 'deepseek',
        default_model: 'deepseek-chat',
        providers: [{
          id: 'deepseek',
          label: 'DeepSeek',
          base_url: 'https://api.deepseek.com/v1',
          default_model: 'deepseek-chat',
          configured: true,
          has_api_key: false,
          disabled: false,
          timeout_seconds: 30,
          is_global_default: true,
          is_project_default: true,
        }],
      },
    }),
    fetchAgent: vi.fn().mockResolvedValue({ kind: 'failed', detail: 'offline' }),
    fetchCustomAgents: vi.fn().mockResolvedValue({ kind: 'ok', value: { agents: [] } }),
  };
});

vi.mock('../../services/retrieval', () => ({
  runRetrievalTrial: vi.fn(),
  fetchRetrievalSettings: vi.fn(),
  fetchSemanticRoutingSettings: vi.fn(),
  saveSemanticRoutingSettings: vi.fn(),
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
vi.mock('../../services/delivery', () => ({
  fetchWordCount: vi.fn(),
  saveWordCountTarget: vi.fn(),
}));
vi.mock('../../services/skills', () => ({
  fetchSettingsSkills: vi.fn(),
  viewSettingsSkill: vi.fn(),
  previewSettingsSkillManage: vi.fn(),
  applySettingsSkillManage: vi.fn(),
  uploadSettingsSkillArchive: vi.fn(),
  previewInstallSettingsSkill: vi.fn(),
  applyInstallSettingsSkill: vi.fn(),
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

const semanticRouting: SemanticRoutingSettings = {
  scope: 'global', strategy: 'rules_first', provider: 'typesafe', providerLabel: 'TypeSafe',
  baseUrl: 'https://api.typesafe.ai/v1', model: 'jev-custom', contextWindowTokens: 32768,
  contextWindowSource: 'user-reported', timeoutSeconds: 7, hasApiKey: false,
  status: 'missing_api_key', routingStatus: 'missing_api_key', secretStorage: 'none',
  configuredToolRoutingMode: 'shadow', toolRoutingModeExplicit: false,
  toolRoutingMode: 'routed', toolRoutingModeOverrideReason: 'semantic_strategy',
  providerCredentials: {
    typesafe: { hasApiKey: false, secretStorage: 'none' },
    'command-code': { hasApiKey: false, secretStorage: 'none' },
  },
};

const project: StoryProject = { id: 'default', name: '决裂之后的小说', description: '一封信。', isImplicit: false };

it('保留切换设置分组后的项目输入，隐藏表单不在可访问树中', async () => {
  render(<SettingsPage projectId="alpha" projectName="测试" onClose={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: '项目与工作区' }));
  fireEvent.change(await screen.findByLabelText('项目名字'), { target: { value: '未保存的新书名' } });
  fireEvent.change(screen.getByLabelText('项目简介'), { target: { value: '未保存的简介' } });
  fireEvent.click(screen.getByRole('button', { name: '外观与排版' }));
  expect(screen.queryByRole('textbox', { name: '项目名字' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '项目与工作区' }));
  expect((await screen.findByLabelText('项目名字') as HTMLInputElement).value).toBe('未保存的新书名');
  expect((screen.getByLabelText('项目简介') as HTMLInputElement).value).toBe('未保存的简介');
  expect(saveStoryProject).not.toHaveBeenCalled();
});

it('保留切换分组后的模型和路由草稿，不把密钥写入存储', async () => {
  render(<SettingsPage projectId="alpha" projectName="测试" onClose={() => {}} />);
  fireEvent.change(await screen.findByLabelText(/^API 密钥/), { target: { value: 'draft-only-key' } });
  fireEvent.click(screen.getByRole('button', { name: '知识检索与工具选择' }));
  fireEvent.click(screen.getByText('高级检索设置'));
  fireEvent.change(await screen.findByLabelText('选工具用的模型'), { target: { value: 'draft-routing-model' } });
  fireEvent.click(screen.getByRole('button', { name: '外观与排版' }));
  fireEvent.click(screen.getByRole('button', { name: '知识检索与工具选择' }));
  expect((await screen.findByLabelText('选工具用的模型') as HTMLInputElement).value).toBe('draft-routing-model');
  fireEvent.click(screen.getByRole('button', { name: '模型服务' }));
  expect((await within(screen.getByTestId('settings-panel')).findByLabelText(/^API 密钥/) as HTMLInputElement).value).toBe('draft-only-key');
  expect(JSON.stringify(localStorage)).not.toContain('draft-only-key');
  expect(JSON.stringify(sessionStorage)).not.toContain('draft-only-key');
});

beforeEach(() => {
  vi.clearAllMocks();
  useSettingsStore.getState().reset();
  vi.mocked(fetchSettingsSkills).mockResolvedValue({
    kind: 'ok',
    catalog: {
      project_id: 'alpha',
      skills: [],
      skipped: [],
      count: 0,
      audit: { stale: [], stale_after_days: 90, count: 0 },
      fingerprint: 'a'.repeat(64),
    },
  });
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
  vi.mocked(fetchSemanticRoutingSettings).mockResolvedValue({ kind: 'ok', settings: semanticRouting });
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
  vi.mocked(saveSemanticRoutingSettings).mockResolvedValue({ kind: 'ok', settings: semanticRouting });
  vi.mocked(saveStoryProject).mockResolvedValue({ kind: 'ok', settings: project });
  vi.mocked(fetchWordCount).mockResolvedValue({
    kind: 'ok',
    report: { chapters: [], total: { words: 0, characters: 0 }, target: null },
  });
  vi.mocked(saveWordCountTarget).mockResolvedValue({ kind: 'ok', target: null });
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
  const groupLabel = label === '检索' || label === '向量' || label === 'AI 检索' || label === '工具选择'
    ? '知识检索与工具选择'
    : label === '外观'
      ? '外观与排版'
      : label === '项目'
        ? '项目与工作区'
        : label;
  fireEvent.click(screen.getByRole('button', { name: groupLabel }));
  if (label === '向量' || label === 'AI 检索' || label === '工具选择') {
    fireEvent.click(screen.getByText('高级检索设置'));
  }
}


describe('plugin pages registered in the settings sidebar', () => {
  it('adds a settings-nav plugin page as its own settings group and renders it as a full page', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/plugins') {
        return new Response(JSON.stringify({ plugins: [{
          id: 'quota', name: 'Command Code Quota', version: '0.3.0', enabled: true,
          pages: [{
            id: 'overview', title: 'Command Code 额度', nav: 'settings',
            layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
          }],
        }] }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      throw new Error(`unexpected fetch: ${url}`);
    }));
    mount();

    const nav = screen.getByRole('navigation', { name: '设置分组' });
    const entry = await within(nav).findByRole('button', { name: 'Command Code 额度' });
    expect(within(nav).getAllByRole('button').slice(-2).map((button) => button.getAttribute('aria-label')))
      .toEqual(['Command Code 额度', '关于']);

    fireEvent.click(entry);

    const frame = await screen.findByTitle('Command Code Quota · Command Code 额度') as HTMLIFrameElement;
    expect(frame.getAttribute('src')).toBe('/api/plugins/quota/pages/overview/index.html?project_id=alpha');

    fireEvent.click(within(nav).getByRole('button', { name: '插件' }));
    expect(screen.queryByTestId('settings-plugin-pages')).toBeNull();
    vi.unstubAllGlobals();
  });

  it('gives a settings iframe page a definite height so it does not collapse to the 150px default', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/plugins') {
        return new Response(JSON.stringify({ plugins: [{
          id: 'quota', name: 'Command Code Quota', version: '0.3.0', enabled: true,
          pages: [{
            id: 'overview', title: 'Command Code 额度', nav: 'settings',
            layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
          }],
        }] }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      throw new Error(`unexpected fetch: ${url}`);
    }));
    mount();

    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(await within(nav).findByRole('button', { name: 'Command Code 额度' }));
    const frame = await screen.findByTitle('Command Code Quota · Command Code 额度') as HTMLIFrameElement;

    // The iframe is flex-1 inside PluginPageHost's h-full section. Without a
    // definite height on its wrapper, percentage heights resolve to auto and
    // the frame collapses to its 150px default, clipping the plugin document.
    const host = frame.closest('section');
    expect(host?.className).toContain('h-full');
    const frameWrap = frame.closest('[data-settings-plugin-frame]');
    expect(frameWrap?.className).toContain('h-[min(78vh,820px)]');
    const card = frame.closest('[data-settings-plugin-page]');
    expect(card?.className).not.toContain('h-full');
    vi.unstubAllGlobals();
  });

  it('drops the settings entry when its plugin is disabled and falls back to a builtin group', async () => {
    let pages = [{
      id: 'overview', title: 'Command Code 额度', nav: 'settings',
      layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
    }];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/plugins') {
        return new Response(JSON.stringify({ plugins: [{
          id: 'quota', name: 'Command Code Quota', version: '0.3.0', enabled: true, pages,
        }] }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      throw new Error(`unexpected fetch: ${url}`);
    }));
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(await within(nav).findByRole('button', { name: 'Command Code 额度' }));
    await screen.findByTitle('Command Code Quota · Command Code 额度');

    pages = [];
    await act(async () => {
      window.dispatchEvent(new Event('storyide:plugins-changed'));
    });

    await waitFor(() => expect(within(nav).queryByRole('button', { name: 'Command Code 额度' })).toBeNull());
    expect(await screen.findByTestId('settings-panel')).toBeTruthy();
    vi.unstubAllGlobals();
  });
});

describe('plugin contributions to existing settings pages', () => {
  it('moves a plugin settings slot below its own settings page and renders booleans as switches', async () => {
    const saved: unknown[] = [];
    const schema = {
      type: 'object',
      properties: {
        dock_enabled: { type: 'boolean', title: '在输入框下方显示额度', default: true },
      },
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/plugins') {
        return new Response(JSON.stringify({ plugins: [{
          id: 'quota', name: 'Command Code Quota', version: '0.3.0', enabled: true,
          pages: [{
            id: 'overview', title: 'Command Code 额度', nav: 'settings',
            layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
          }],
          slots: [{ id: 'options', slot: 'settings.section', title: 'Command Code 额度选项', layout: { kind: 'settings' } }],
          settings_schema: schema,
        }] }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (url === '/api/plugins/quota/settings') {
        if (init?.method === 'PUT') {
          saved.push(JSON.parse(String(init.body)));
          return new Response(JSON.stringify({ values: { dock_enabled: false }, schema }), {
            status: 200, headers: { 'content-type': 'application/json' },
          });
        }
        return new Response(JSON.stringify({ values: { dock_enabled: true }, schema }), {
          status: 200, headers: { 'content-type': 'application/json' },
        });
      }
      throw new Error(`unexpected fetch: ${url}`);
    }));
    mount();

    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(await within(nav).findByRole('button', { name: 'Command Code 额度' }));
    const frame = await screen.findByTitle('Command Code Quota · Command Code 额度');
    const toggle = await screen.findByRole('switch', { name: '在输入框下方显示额度' });
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    expect(frame.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(toggle);
    await waitFor(() => expect(saved).toEqual([{ dock_enabled: false }]));

    fireEvent.click(within(nav).getByRole('button', { name: '插件' }));
    const pluginsPanel = await screen.findByTestId('plugins-settings');
    const pluginsGroup = pluginsPanel.parentElement?.parentElement as HTMLElement;
    expect(within(pluginsGroup).queryByText('Command Code 额度选项')).toBeNull();
    vi.unstubAllGlobals();
  });

  it('renders a settings.section slot inside the plugins group beside the plugin list', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/plugins') {
        return new Response(JSON.stringify({ plugins: [{
          id: 'quota', name: 'Command Code Quota', version: '0.3.0', enabled: true,
          slots: [{ id: 'options', slot: 'settings.section', title: 'Command Code 额度选项', layout: { kind: 'settings' } }],
          settings_schema: {
            type: 'object',
            properties: { dock_enabled: { type: 'boolean', title: '在输入框下方显示额度', default: true } },
          },
        }] }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (url === '/api/plugins/quota/settings') {
        return new Response(JSON.stringify({
          values: { dock_enabled: true },
          schema: { type: 'object', properties: { dock_enabled: { type: 'boolean', title: '在输入框下方显示额度' } } },
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      throw new Error(`unexpected fetch: ${url}`);
    }));
    mount();
    await openGroup('插件');

    expect(await screen.findByText('Command Code 额度选项')).toBeTruthy();
    expect(await screen.findByLabelText('在输入框下方显示额度')).toBeTruthy();
    vi.unstubAllGlobals();
  });
});

describe('settings page', () => {
  it('辅助模型字段也使用清晰中文，不暴露协议字段作标签', async () => {
    mount();
    await openGroup('AI 检索');
    expect(await screen.findByLabelText('AI 检索服务商')).toBeTruthy();
    expect(screen.getByLabelText('AI 检索服务地址')).toBeTruthy();
    expect(screen.getByLabelText('AI 检索 API 密钥')).toBeTruthy();
    expect(screen.queryByText('Provider', { exact: true })).toBeNull();
  });
  it('keeps index failures outside folded tuning controls', async () => {
    vi.mocked(fetchIndexStatus).mockResolvedValue({ kind: 'failed', detail: '索引离线' });
    mount();
    await openGroup('检索');
    const error = await screen.findByRole('alert');
    expect(error.textContent).toContain('索引离线');
    expect(error.closest('details')).toBeNull();
    expect(screen.getByText('调整检索偏好与试搜').closest('details')?.open).toBe(false);
  });

  it('has nine consolidated groups ordered by scope with Plugins before About and lands on connection', async () => {
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    const labels = within(nav).getAllByRole('button').map((button) => button.getAttribute('aria-label'));
    expect(labels).toEqual([
      '项目与工作区',
      '对话与默认智能体',
      '技能库',
      '模型服务',
      '知识检索与工具选择',
      '网页搜索与外部工具',
      '外观与排版',
      '插件',
      '关于',
    ]);
    await waitFor(() => expect(screen.getByTestId('settings-panel')).toBeTruthy());
  });

  it('按常用词查找分组，回车进入唯一匹配，清除筛选后保留当前组', async () => {
    mount();
    const nav = within(screen.getByRole('navigation', { name: '设置分组' }));
    const search = nav.getByRole('searchbox', { name: '查找设置' });
    for (const [query, label] of [['备份', '项目与工作区'], ['API Key', '模型服务'], ['mcp', '网页搜索与外部工具'], ['字体', '外观与排版']]) {
      fireEvent.change(search, { target: { value: query } });
      expect(nav.getAllByRole('button').map(button => button.getAttribute('aria-label'))).toEqual([label]);
    }
    fireEvent.keyDown(search, { key: 'Enter' });
    expect(nav.getByRole('button', { name: '外观与排版' }).getAttribute('aria-pressed')).toBe('true');
    expect(nav.getAllByRole('button')).toHaveLength(9);
    fireEvent.change(search, { target: { value: '不存在的条目' } });
    expect(nav.getByRole('status').textContent).toContain('没有匹配');
    const bubble = vi.fn();
    window.addEventListener('keydown', bubble);
    try {
      fireEvent.keyDown(search, { key: 'Escape' });
      expect(bubble).not.toHaveBeenCalled();
      expect(nav.getAllByRole('button')).toHaveLength(9);
    } finally {
      window.removeEventListener('keydown', bubble);
    }
  });

  it('控制切换未保存的分组时，清楚标注哪一项还保留着草稿', async () => {
    mount();
    const nav = within(screen.getByRole('navigation', { name: '设置分组' }));
    const project = nav.getByRole('button', { name: '项目与工作区' });
    fireEvent.click(project);
    fireEvent.change(await screen.findByLabelText('项目名字'), { target: { value: '未定稿' } });
    fireEvent.click(nav.getByRole('button', { name: '外观与排版' }));
    await waitFor(() => expect(project.getAttribute('aria-description')).toContain('未保存'));
  });

  it('exposes Skills library as its own top-level group and routes semantic routing under retrieval', async () => {
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(within(nav).getByRole('button', { name: '技能库' }));
    expect(await screen.findByTestId('skills-settings-panel')).toBeTruthy();
    expect(await screen.findByText(/还没有可用技能/)).toBeTruthy();

    fireEvent.click(within(nav).getByRole('button', { name: '知识检索与工具选择' }));
    expect((await screen.findByTestId('knowledge-scope-note')).textContent).toContain('所有项目');
    expect(await screen.findByText(/按关键词、意思和故事关系/)).toBeTruthy();
    fireEvent.click(screen.getByText('高级检索设置'));
    expect(await screen.findByLabelText('选工具用的模型')).toBeTruthy();
  });

  it('opens web search and MCP tools inside their own integrations group', async () => {
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(within(nav).getByRole('button', { name: '网页搜索与外部工具' }));
    expect(await screen.findByRole('region', { name: '网页搜索设置' })).toBeTruthy();
    const tabs = screen.getByRole('tablist', { name: '外部连接分类' });
    fireEvent.click(within(tabs).getByRole('tab', { name: '外部工具（MCP）' }));
    expect(await screen.findByRole('region', { name: '外部工具（MCP）' })).toBeTruthy();
  });

  it('lets the default agent summary card navigate directly to the Agents workspace', async () => {
    const onNavigateSection = vi.fn();
    render(<SettingsPage projectId="alpha" projectName="决裂之后的小说" onClose={vi.fn()} onNavigateSection={onNavigateSection} />);
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(within(nav).getByRole('button', { name: '对话与默认智能体' }));
    const jump = await screen.findByRole('button', { name: /前往智能体工作区编辑/ });
    const modes = screen.getByRole('tablist', { name: '新建对话默认授权模式' });
    expect(within(modes).getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['帮我批准', '请求批准', '完全访问权限']);
    fireEvent.click(jump);
    expect(onNavigateSection).toHaveBeenCalledWith('agents');
  });

  it('opens the consolidated Project and workspace group with both ProjectGroup and WorkspacePanel', async () => {
    mount();
    const nav = screen.getByRole('navigation', { name: '设置分组' });
    fireEvent.click(within(nav).getByRole('button', { name: '项目与工作区' }));
    expect(await screen.findByLabelText('项目名字')).toBeTruthy();
    expect(await screen.findByTestId('workspace-panel')).toBeTruthy();
  });

  it('uses an accessible HeroUI trigger for compact settings navigation', async () => {
    mount();
    expect(screen.getByRole('button', { name: /设置分组/ })).toBeTruthy();
  });

  it('links settings field labels and help text for assistive technology', async () => {
    mount();
    await openGroup('检索');

    const modeField = await screen.findByLabelText('检索方式');
    const modeDescriptionId = modeField.getAttribute('aria-describedby');
    expect(modeDescriptionId).toBeTruthy();

    expect(screen.getByRole('switch', { name: '启用检索' })).toBeTruthy();

    const resultLimit = screen.getByLabelText('每次最多显示几条');
    const resultLimitDescriptionId = resultLimit.getAttribute('aria-describedby');
    expect(resultLimitDescriptionId).toBeTruthy();
    expect(document.getElementById(resultLimitDescriptionId ?? '')?.textContent)
      .toContain('1–100');
    expect(document.getElementById(modeDescriptionId!)?.textContent).toContain('混合检索会按关键词、意思和故事关系查找内容');
  });

  it('keeps an unknown saved select value visible until the author changes it', async () => {
    vi.mocked(fetchRetrievalSettings).mockResolvedValueOnce({
      kind: 'ok', settings: { ...retrieval, retrievalMode: 'future-mode' },
    });
    mount();
    await openGroup('检索');

    expect(await screen.findByRole('button', { name: /未识别的当前值（future-mode）/ })).toBeTruthy();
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

    // 作者可以直接按提示修正，排查时还能展开原始原因。
    expect(await screen.findByText(/请为每项检索偏好填写非负数/)).toBeTruthy();
    expect(screen.getByText(/rag_weights_rejected/).closest('details')?.open).toBe(false);
    await waitFor(() => expect(screen.getByTestId('settings-group-notice').textContent).toContain('rag_weights_rejected'));
    expect(screen.getByTestId('settings-group-notice').textContent).toContain('not all zero');
  });

  it('keeps a bounded retrieval number as a draft until blur, then saves its normalized value', async () => {
    mount();
    await openGroup('检索');

    const resultLimit = await screen.findByLabelText('每次最多显示几条') as HTMLInputElement;
    fireEvent.change(resultLimit, { target: { value: '150' } });
    expect(resultLimit.value).toBe('150');
    expect(saveRetrievalSettings).not.toHaveBeenCalled();

    fireEvent.blur(resultLimit);
    await waitFor(() => expect(saveRetrievalSettings).toHaveBeenCalledWith('alpha', { maxResults: 100 }));
  });

  it('saves off while retaining the hidden semantic model configuration', async () => {
    vi.mocked(saveSemanticRoutingSettings).mockResolvedValueOnce({
      kind: 'ok', settings: { ...semanticRouting, strategy: 'off' },
    });
    mount();
    await openGroup('工具选择');

    expect(await screen.findByLabelText('按任务选择工具')).toBeTruthy();
    for (const label of ['关闭', '仅用规则', '规则优先', '模型优先']) {
      expect(screen.getByRole('tab', { name: label })).toBeTruthy();
    }
    fireEvent.click(screen.getByRole('tab', { name: '关闭' }));
    expect(screen.queryByLabelText('选工具用的模型')).toBeNull();
    expect(screen.queryByLabelText('TypeSafe API 密钥')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '保存工具选择设置' }));

    await waitFor(() => expect(saveSemanticRoutingSettings).toHaveBeenCalledWith('alpha', {
      strategy: 'off', provider: 'typesafe', model: 'jev-custom', timeoutSeconds: 7,
    }));
    expect(await screen.findByText(/已保存，下次发送消息时生效/)).toBeTruthy();
    expect(screen.getByText(/已保存：关闭/)).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: '规则优先' }));
    expect((screen.getByLabelText('选工具用的模型') as HTMLInputElement).value).toBe('jev-custom');
    expect((screen.getByLabelText('选工具的等待时间') as HTMLInputElement).value).toBe('7');
  });

  it('recomputes semantic availability from the selected provider draft', async () => {
    const configuredTypesafe = {
      ...semanticRouting,
      hasApiKey: true,
      status: 'configured',
      routingStatus: 'configured',
      providerCredentials: {
        typesafe: { hasApiKey: true, secretStorage: 'process-memory' },
        'command-code': { hasApiKey: false, secretStorage: 'none' },
      },
    } satisfies SemanticRoutingSettings;
    vi.mocked(fetchSemanticRoutingSettings).mockResolvedValueOnce({
      kind: 'ok', settings: configuredTypesafe,
    });
    mount();
    await openGroup('工具选择');

    expect(await screen.findByText(/还没测试选工具的模型能否连接/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /选工具用的模型服务/ }));
    fireEvent.click(screen.getByRole('option', { name: 'CommandCode' }));

    expect(await screen.findByText(/还没有为选工具的模型设置密钥/)).toBeTruthy();
    expect(screen.queryByText(/还没测试选工具的模型能否连接/)).toBeNull();
  });

  it('clearing the selected semantic provider key immediately clears its draft status', async () => {
    const configuredTypesafe = {
      ...semanticRouting,
      hasApiKey: true,
      status: 'configured',
      routingStatus: 'configured',
      providerCredentials: {
        typesafe: { hasApiKey: true, secretStorage: 'process-memory' },
        'command-code': { hasApiKey: false, secretStorage: 'none' },
      },
    } satisfies SemanticRoutingSettings;
    vi.mocked(fetchSemanticRoutingSettings).mockResolvedValueOnce({
      kind: 'ok', settings: configuredTypesafe,
    });
    mount();
    await openGroup('工具选择');
    await screen.findByText(/还没测试选工具的模型能否连接/);

    fireEvent.click(screen.getByRole('button', { name: '清除已保存的 TypeSafe 密钥' }));

    expect(screen.getByText(/TypeSafe API 密钥（未配置/)).toBeTruthy();
    expect(screen.getByText(/还没有为选工具的模型设置密钥/)).toBeTruthy();
    vi.mocked(saveSemanticRoutingSettings).mockResolvedValueOnce({
      kind: 'ok', settings: {
        ...configuredTypesafe,
        hasApiKey: false,
        status: 'missing_api_key',
        routingStatus: 'missing_api_key',
        providerCredentials: {
          typesafe: { hasApiKey: false, secretStorage: 'none' },
          'command-code': { hasApiKey: false, secretStorage: 'none' },
        },
      },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存工具选择设置' }));

    await waitFor(() => expect(saveSemanticRoutingSettings).toHaveBeenCalledWith('alpha', {
      strategy: 'rules_first', provider: 'typesafe', model: 'jev-custom', timeoutSeconds: 7, clearApiKey: true,
    }));
  });

  it('describes all semantic strategies against the full routing contract', async () => {
    mount();
    await openGroup('工具选择');
    await screen.findByLabelText('按任务选择工具');

    expect(screen.getByText(/先用本地规则选择工具/)).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: '模型优先' }));
    expect(screen.getByText(/先让模型选择工具/)).toBeTruthy();
  });

  it('associates semantic model and timeout guidance with their fields', async () => {
    mount();
    await openGroup('工具选择');
    const model = await screen.findByLabelText('选工具用的模型');
    const timeout = screen.getByLabelText('选工具的等待时间');
    const describedText = (field: HTMLElement) => (field.getAttribute('aria-describedby') ?? '')
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent ?? '')
      .join(' ');

    expect(describedText(model)).toContain('默认 jev-latest');
    expect(describedText(model)).toContain('Jev 一次最多处理');
    expect(describedText(timeout)).toContain('1–30 秒');
  });

  it('keeps the advanced retrieval disclosure description separate and associated', async () => {
    mount();
    await openGroup('检索');
    const trigger = screen.getByRole('button', { name: '高级检索设置' });
    const descriptionId = trigger.getAttribute('aria-describedby');

    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId!)?.textContent).toContain('按意思查找、结果排序、AI 检索');
  });

  it('keeps an off-mode draft and the saved mode when the server refuses the change', async () => {
    vi.mocked(saveSemanticRoutingSettings).mockResolvedValueOnce({
      kind: 'refused', code: 'settings_rejected', message: '拒绝保存',
    });
    mount();
    await openGroup('工具选择');
    await screen.findByLabelText('按任务选择工具');
    fireEvent.click(screen.getByRole('tab', { name: '关闭' }));
    fireEvent.click(screen.getByRole('button', { name: '保存工具选择设置' }));

    expect(await screen.findByText(/拒绝保存/)).toBeTruthy();
    expect(screen.queryByLabelText('选工具用的模型')).toBeNull();
    expect((screen.getByRole('button', { name: '保存工具选择设置' }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByText(/已保存：规则优先/)).toBeTruthy();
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
    await screen.findByLabelText('试搜内容');

    fireEvent.change(screen.getByLabelText('试搜内容'), { target: { value: '城北驿站' } });
    fireEvent.click(screen.getByRole('button', { name: '试搜' }));

    await waitFor(() => expect(runRetrievalTrial).toHaveBeenCalledWith('alpha', '城北驿站'));
    const result = await screen.findByTestId('retrieval-trial-result');
    expect(result.textContent).toContain('128 段');
    expect(result.textContent).toContain('混合');
    expect(result.textContent).not.toContain('hybrid');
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

    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/连接|网络|服务/));
    expect(screen.getByRole('alert').textContent).not.toContain('network');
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
    // 先让甲的读取确实进入在途，再制造切项目；不依赖子表单的挂载时机。
    await waitFor(() => expect(fetchIndexStatus).toHaveBeenCalledWith('alpha'));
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
    expect(screen.getAllByText('默认模型在本机运行，不需要密钥。').length).toBeGreaterThan(0);

    const embeddingGroup = screen.getByRole('region', { name: '按意思查找（向量模型）' });
    fireEvent.click(within(embeddingGroup).getByRole('tab', { name: 'API' }));
    await waitFor(() => expect(vi.mocked(saveEmbeddingSettings)).toHaveBeenCalledWith('alpha', { provider: 'openai-compatible' }));
  });

  it('shows the agentic context budget without internal diagnostics', async () => {
    mount();
    await openGroup('AI 检索');
    const budget = await screen.findByTestId('context-budget');

    expect((screen.getByLabelText('AI 检索上下文长度上限') as HTMLInputElement).value).toBe('32768');
    expect(budget.textContent).toContain('24576 tokens');
    expect(budget.textContent).toContain('73728 字');
    expect(budget.textContent).not.toContain('有效预算仍由服务端计算');
    expect(screen.queryByText('只读事实')).toBeNull();
    expect(screen.queryByText(/openai-compatible 已配置/)).toBeNull();
    expect(screen.queryByText(/最多检索轮数：2/)).toBeNull();
  });

  it('does not fetch the Agentic catalog again when its metadata is saved', async () => {
    const saved = { ...agentic, provider: 'glm', baseUrl: 'https://example.test', model: 'glm-x' };
    const limits = { contextWindow: 65536, maxOutputTokens: 8192, contextWindowSource: 'provider' };
    vi.mocked(fetchAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: saved });
    vi.mocked(fetchAgenticRagModels).mockResolvedValue({
      kind: 'ok',
      catalog: {
        status: 'succeeded', provider: 'glm', models: ['glm-x'], source: 'remote', metadataSource: 'provider',
        modelMetadata: { 'glm-x': { ...limits, metadataSource: 'provider' } },
      },
    });
    vi.mocked(saveAgenticRagSettings).mockResolvedValue({ kind: 'ok', settings: { ...saved, ...limits } });
    render(<AgenticGroup projectId="alpha" />);
    await waitFor(() => expect(saveAgenticRagSettings).toHaveBeenCalledTimes(1));
    await act(async () => { await new Promise((resolve) => window.setTimeout(resolve, 0)); });
    expect(fetchAgenticRagModels).toHaveBeenCalledTimes(1);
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
    await openGroup('AI 检索');
    await waitFor(() => expect(screen.getByTestId('agentic-context-window-source').textContent).toBe('智谱官方文档'));
    expect((screen.getByLabelText('AI 检索上下文长度上限') as HTMLInputElement).value).toBe('200000');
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
    await openGroup('AI 检索');
    await screen.findByRole('button', { name: /思考模式/ });
    fireEvent.click(screen.getByRole('button', { name: /思考模式/ }));
    fireEvent.click(screen.getByRole('option', { name: '开启思考' }));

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

  it('删除结果未知时先核对，不提示作者连续重试删除', async () => {
    vi.mocked(fetchStoryProject).mockResolvedValueOnce({ kind: 'ok', project: { ...project, id: 'alpha' } });
    const projects = await import('../../services/projects');
    const remove = vi.spyOn(projects, 'deleteProject').mockResolvedValue({ kind: 'failed', detail: 'offline' });
    try {
      mount();
      await openGroup('项目');
      fireEvent.click(await screen.findByRole('button', { name: '删除当前项目…' }));
      fireEvent.change(screen.getByLabelText('确认项目名称'), { target: { value: project.name } });
      const confirm = screen.getByRole('button', { name: '确认删除项目' }) as HTMLButtonElement;
      fireEvent.click(confirm);
      expect(await screen.findByText(/无法.*删除结果.*项目列表/)).toBeTruthy();
      expect(confirm.disabled).toBe(true);
      expect(remove).toHaveBeenCalledExactlyOnceWith('alpha');
    } finally {
      remove.mockRestore();
    }
  });

  it('auto-saves drafting cadence mode independently of project name and rolls back on failure', async () => {
    vi.mocked(fetchStoryProject).mockResolvedValueOnce({
      kind: 'ok',
      project: { ...project, name: '', draftingCadenceMode: 'single_polish' },
    });
    vi.mocked(saveStoryProject).mockResolvedValueOnce({
      kind: 'ok',
      settings: { ...project, name: '', draftingCadenceMode: 'continuous_draft' },
    });
    mount();
    await openGroup('项目');
    await screen.findByTestId('drafting-cadence-mode-row');

    // Empty name disables basic-info Save, but cadence mode auto-saves immediately on toggle.
    expect((screen.getByRole('button', { name: '保存' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('tab', { name: '连续草稿模式' }));
    await waitFor(() => expect(saveStoryProject).toHaveBeenCalledWith('alpha', {
      draftingCadenceMode: 'continuous_draft',
    }));
    expect((await screen.findByTestId('cadence-save-notice')).textContent).toBe('已保存');

    // Roll back on save error.
    vi.mocked(saveStoryProject).mockResolvedValueOnce({ kind: 'failed', detail: 'boom' });
    fireEvent.click(screen.getByRole('tab', { name: '逐章精修（默认）' }));
    await waitFor(() => expect(screen.getByTestId('cadence-save-error').textContent).toContain('boom'));
    expect(screen.getByRole('tab', { name: '连续草稿模式' }).getAttribute('aria-selected')).toBe('true');
  });

  it('shows project overview counts and saves the book word target', async () => {
    vi.mocked(fetchStoryProject).mockResolvedValue({
      kind: 'ok',
      project: {
        ...project,
        createdAt: '2026-12-01T00:00:00Z',
        updatedAt: '2026-12-15T00:00:00Z',
        counts: {
          chapters: 3, documents: 4, conversations: 2, entities: 5,
          relationships: 6, facts: 7, threads: 8,
        },
        blueprint: { bookAdopted: true, chaptersAdopted: 2 },
      },
    });
    vi.mocked(fetchWordCount).mockResolvedValue({
      kind: 'ok',
      report: {
        chapters: [],
        total: { words: 1234, characters: 1300 },
        target: { words: 5000, characters: null },
      },
    });
    vi.mocked(saveWordCountTarget).mockResolvedValue({
      kind: 'ok',
      target: { words: 6000, characters: null },
    });
    mount();
    await openGroup('项目');

    expect(await screen.findByText('项目概览')).toBeTruthy();
    expect(await screen.findByText('章节')).toBeTruthy();
    expect(screen.getByText('全书蓝图：已采用 · 章节蓝图：2 章已采用')).toBeTruthy();
    expect(await screen.findByText(/当前 1,234 字/)).toBeTruthy();
    expect(screen.queryByLabelText('目标字符数')).toBeNull();
    const target = await screen.findByLabelText('目标字数');
    fireEvent.change(target, { target: { value: '6000' } });
    fireEvent.blur(target);
    fireEvent.click(screen.getByRole('button', { name: '保存目标' }));
    await waitFor(() => expect(saveWordCountTarget).toHaveBeenCalledWith('alpha', {
      words: 6000, characters: null,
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

    // 主导航栏样式
    fireEvent.click(screen.getByRole('tab', { name: '紧凑' }));
    expect(useLayoutStore.getState().navRailMode).toBe('compact');
    fireEvent.click(screen.getByRole('tab', { name: '自动' }));
    expect(useLayoutStore.getState().navRailMode).toBe('auto');

    // 7 项阅读与排版偏好 + 实时预览
    const preview = screen.getByTestId('appearance-typography-preview');
    fireEvent.change(screen.getByLabelText('字号'), { target: { value: '20' } });
    expect(preview.style.fontSize).toBe('20px');
    fireEvent.change(screen.getByLabelText('行距'), { target: { value: '2.2' } });
    expect(preview.style.lineHeight).toBe('2.2');
    fireEvent.change(screen.getByLabelText('正文宽度'), { target: { value: '640' } });
    expect(preview.style.maxWidth).toBe('640px');
    fireEvent.change(screen.getByLabelText('段间距'), { target: { value: 'large' } });
    fireEvent.click(screen.getByRole('switch', { name: '首行缩进' }));
    fireEvent.click(screen.getByRole('switch', { name: '打字机模式' }));
    fireEvent.click(screen.getByRole('switch', { name: '聚焦段落' }));
    fireEvent.click(screen.getByRole('button', { name: '恢复默认排版' }));
    expect(preview.style.fontSize).toBe('16px');

    useLayoutStore.getState().setSidebarCollapsed(false);
    useThemeStore.getState().setTheme('light');
  });
});
