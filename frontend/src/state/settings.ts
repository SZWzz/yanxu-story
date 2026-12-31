import { create } from 'zustand';

import {
  fetchModelSettings,
  saveModelSettings,
  testConnection,
  type ModelSettings,
  type ProviderTestOptions,
} from '../services/settings';

/**
 * The provider-settings face (T18 第 3 步).
 *
 * Two promises live here. The api key is write-only: this store holds `hasApiKey`, never a
 * key, so a re-render or a reload cannot echo a secret back into the DOM. And a connection
 * test only checks the provider catalog; it does not generate text. A catalog hit does not
 * prove inference access when a provider exposes its model list publicly.
 */

export type TestState =
  | { kind: 'idle' }
  | { kind: 'testing' }
  | { kind: 'connected'; provider: string; model: string }
  | { kind: 'simulated' }
  | { kind: 'unreachable'; code: string; message: string }
  | { kind: 'failed'; detail: string }
  | { kind: 'unauthorized' };

export const TEST_LABEL: Record<TestState['kind'], string> = {
  idle: '还没有测试过',
  testing: '测试中',
  connected: '模型目录可用',
  simulated: '这是模拟答复，不算真实连接',
  unreachable: '连不上',
  failed: '测试没有送达',
  unauthorized: '需要登录',
};

export type SaveOutcome = 'ok' | 'refused' | 'unauthorized' | 'failed';

/**
 * 「读到了但没配」「还没读到」「读失败了」「要登录」是四件不同的事，必须分着存。
 * 之前它们全塌成 `settings === null`，于是界面只可能说一句「未配置模型」——
 * 而 F01 实测到的正是这句假话：服务端明明配好了，界面仍然这么写。
 */
export type SettingsStatus = 'idle' | 'loading' | 'ready' | 'unauthorized' | 'failed';

export type { ModelSettings };

interface SettingsState {
  projectId: string | null;
  generation: number;
  settings: ModelSettings | null;
  status: SettingsStatus;
  loading: boolean;
  saving: boolean;
  detail: string;
  notice: string | null;
  test: TestState;
  load: (projectId: string) => Promise<void>;
  save: (patch: Parameters<typeof saveModelSettings>[1]) => Promise<SaveOutcome>;
  runTest: (options?: ProviderTestOptions) => Promise<TestState['kind']>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

export const useSettingsStore = create<SettingsState>()((set, get) => {
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  return {
    projectId: null,
    generation: 0,
    settings: null,
    status: 'idle',
    loading: false,
    saving: false,
    detail: '',
    notice: null,
    test: { kind: 'idle' },

    load: async (projectId) => {
      const generation = get().generation + 1;
      set({ projectId, generation, loading: true, status: 'loading', detail: '' });
      const result = await fetchModelSettings(projectId);
      if (!mine(projectId, generation)) return;
      set({ loading: false });
      if (result.kind === 'unauthorized') {
        set({ status: 'unauthorized', detail: '需要登录' });
        return;
      }
      if (result.kind !== 'ok') {
        set({ status: 'failed', detail: result.detail });
        return;
      }
      set({ settings: result.settings, status: 'ready' });
    },

    save: async (patch) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      set({ saving: true });
      const result = await saveModelSettings(projectId, patch);
      if (!mine(projectId, generation)) return 'failed';
      set({ saving: false });
      if (result.kind === 'refused') {
        set({ notice: `设置没有被收下：${result.message}` });
        return 'refused';
      }
      if (result.kind !== 'ok') {
        set({ notice: '设置没有送达。' });
        return result.kind;
      }
      set({
        settings: result.settings,
        status: 'ready',
        // A changed provider invalidates the previous answer about the old one.
        test: { kind: 'idle' },
        notice: patch.apiKey ? '已保存。为保护密钥，保存后不再显示。' : null,
      });
      return 'ok';
    },

    runTest: async (options) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      set({ test: { kind: 'testing' } });
      const result = await testConnection(projectId, options);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind === 'unauthorized') set({ test: { kind: 'unauthorized' } });
      else if (result.kind === 'failed') set({ test: { kind: 'failed', detail: result.detail } });
      else if (result.kind === 'connected') set({ test: { kind: 'connected', provider: result.provider, model: result.model } });
      else if (result.kind === 'simulated') set({ test: { kind: 'simulated' } });
      else set({ test: { kind: 'unreachable', code: result.code, message: result.message } });
      return get().test.kind;
    },

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        settings: null,
        status: 'idle',
        loading: false,
        saving: false,
        detail: '',
        notice: null,
        test: { kind: 'idle' },
      })),
  };
});
