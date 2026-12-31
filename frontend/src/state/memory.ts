import { authorErrorDetail } from '../lib/authorLabels';
import { create } from 'zustand';

import {
  activateLongTerm,
  addLayerEntry,
  fetchMemoryFace,
  forgetLongTerm,
  proposeLongTerm,
  removeLayerEntry,
  replaceShortTerm,
  updateLayerEntry,
  type LayerName,
  type MemoryLayer,
  type MemoryRow,
} from '../services/memory';

/**
 * The agent-memory face (T18 第 3 步).
 *
 * The line this store exists to keep visible is the one §7.1 draws: a candidate is not
 * canon. `propose` can only ever produce a candidate (the server says so), `activate` is
 * the author's explicit act, and every write carries the revision the panel actually
 * rendered — a stale view gets a refusal, not a silent overwrite.
 */

export type MemoryOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed';

interface MemoryState {
  projectId: string | null;
  generation: number;
  query: string;
  active: MemoryRow[];
  candidates: MemoryRow[];
  shortTerm: { content?: string; revision?: number } | null;
  layers: { author: MemoryLayer | null; project: MemoryLayer | null };
  loading: boolean;
  detail: string;
  notice: string | null;
  setQuery: (query: string) => void;
  load: (projectId: string) => Promise<void>;
  propose: (args: { kind: string; content: string; title?: string }) => Promise<MemoryOutcome>;
  activate: (memoryId: string) => Promise<MemoryOutcome>;
  forget: (memoryId: string) => Promise<MemoryOutcome>;
  writeShortTerm: (content: string) => Promise<MemoryOutcome>;
  addLayer: (layer: LayerName, text: string) => Promise<MemoryOutcome>;
  updateLayer: (layer: LayerName, entryId: string, text: string) => Promise<MemoryOutcome>;
  removeLayer: (layer: LayerName, entryId: string) => Promise<MemoryOutcome>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

export const useMemoryStore = create<MemoryState>()((set, get) => {
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  const outcomeOf = (result: {
    kind: string;
    code?: string;
    message?: string;
    detail?: unknown;
  }): MemoryOutcome => {
    if (result.kind === 'ok') return 'ok';
    if (result.kind === 'refused') {
      if (result.code === 'over_capacity') {
        const capacity = (result.detail ?? {}) as Record<string, unknown>;
        const used = Number(capacity.used_chars ?? 0);
        const max = Number(capacity.max_chars ?? 0);
        set({ notice: `这一层已经写满（${used}/${max} 字符）。先合并或删掉一条再写。` });
        return 'refused';
      }
      set({
        notice:
          result.code === 'revision_conflict' || result.code === 'precondition_failed'
            ? '这条记忆已有改动，请刷新后核对。'
            : `未能保存：${authorErrorDetail(result.message ?? result.code ?? '操作未获允许')}`,
      });
    }
    return result.kind as MemoryOutcome;
  };

  const replace = (rows: MemoryRow[], row: MemoryRow) => [
    row,
    ...rows.filter((item) => item.id !== row.id),
  ];

  return {
    projectId: null,
    generation: 0,
    query: '',
    active: [],
    candidates: [],
    shortTerm: null,
    layers: { author: null, project: null },
    loading: false,
    detail: '',
    notice: null,

    setQuery: (query) => set({ query }),

    load: async (projectId) => {
      const generation = get().generation + 1;
      set({ projectId, generation, loading: true, detail: '' });
      const result = await fetchMemoryFace(projectId, get().query);
      if (!mine(projectId, generation)) return;
      set({ loading: false });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? authorErrorDetail(result.detail) : '读取失败' });
        return;
      }
      set({
        active: result.face.active,
        candidates: result.face.candidates,
        shortTerm: result.face.shortTerm,
        layers: result.face.layers ?? { author: null, project: null },
      });
    },

    propose: async (args) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await proposeLongTerm(projectId, args);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      // 服务端给的行原样进候选列表：它标的是 candidate，界面不改成 active。
      set((state) => ({
        candidates: replace(state.candidates, result.row),
        notice: '已记为候选。你点击「采用」后，助手才会参考它。',
      }));
      return 'ok';
    },

    activate: async (memoryId) => {
      const { projectId, candidates } = get();
      if (!projectId) return 'failed';
      const row = candidates.find((item) => item.id === memoryId);
      if (!row) return 'failed';
      const generation = get().generation;
      const result = await activateLongTerm(projectId, memoryId, row.revision);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind === 'not-found') {
        set({ notice: '这条候选已经不在了，重新读取一下。', candidates: candidates.filter((item) => item.id !== memoryId) });
        return 'not-found';
      }
      if (result.kind !== 'ok') return outcomeOf(result);
      set((state) => ({
        candidates: state.candidates.filter((item) => item.id !== memoryId),
        active: replace(state.active, result.row),
        notice: '已采用，助手会参考这条记忆。',
      }));
      return 'ok';
    },

    forget: async (memoryId) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const row = [...get().active, ...get().candidates].find((item) => item.id === memoryId);
      if (!row) return 'failed';
      const generation = get().generation;
      const result = await forgetLongTerm(projectId, memoryId, row.revision);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      set((state) => ({
        active: state.active.filter((item) => item.id !== memoryId),
        candidates: state.candidates.filter((item) => item.id !== memoryId),
        notice: '助手将不再参考这条记忆，原记录仍会保留。',
      }));
      return 'ok';
    },

    writeShortTerm: async (content) => {
      const { projectId, shortTerm } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const revision = shortTerm?.revision ?? null;
      const result = await replaceShortTerm(projectId, content, revision);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      set({
        shortTerm: { content: result.row.content, revision: result.row.revision },
        notice: null,
      });
      return 'ok';
    },

    addLayer: async (layer, text) => {
      const { projectId, layers } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await addLayerEntry(projectId, layer, text, layers[layer]?.revision ?? null);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      set((state) => ({ layers: { ...state.layers, [layer]: result.layer }, notice: null }));
      return 'ok';
    },

    updateLayer: async (layer, entryId, text) => {
      const { projectId, layers } = get();
      if (!projectId) return 'failed';
      const current = layers[layer];
      if (!current) return 'failed';
      const generation = get().generation;
      const result = await updateLayerEntry(projectId, layer, entryId, text, current.revision);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      set((state) => ({ layers: { ...state.layers, [layer]: result.layer }, notice: null }));
      return 'ok';
    },

    removeLayer: async (layer, entryId) => {
      const { projectId, layers } = get();
      if (!projectId) return 'failed';
      const current = layers[layer];
      if (!current) return 'failed';
      const generation = get().generation;
      const result = await removeLayerEntry(projectId, layer, entryId, current.revision);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') return outcomeOf(result);
      set((state) => ({ layers: { ...state.layers, [layer]: result.layer }, notice: null }));
      return 'ok';
    },

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        query: '',
        active: [],
        candidates: [],
        shortTerm: null,
        layers: { author: null, project: null },
        loading: false,
        detail: '',
        notice: null,
      })),
  };
});
