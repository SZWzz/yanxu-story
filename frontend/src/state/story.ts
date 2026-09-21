import { create } from 'zustand';

import {
  createEntity,
  createFact,
  createRelationship,
  createThread,
  fetchEntities,
  fetchEntityTypes,
  fetchFacts,
  fetchRelationTypes,
  fetchRelationships,
  fetchThreads,
  patchFact as patchFactRequest,
  storyDocumentPath,
  updateEntity,
  type EntityTypeOption,
  type StoryEntityRow,
  type StoryFactRow,
  type StoryRelationshipRow,
  type StoryThreadRow,
} from '../services/story';

/**
 * The story surfaces (T18): 设定 / 关系 / 事实 / 伏笔（后两面 T18 补第 2 段接上写入口）.
 *
 * This store is the only owner of that state, and it holds nothing the server did not
 * answer: every list is a listing it fetched for one project, and a record's source is
 * the document path *the server* recorded for it (`document_sync`,
 * `metadata.story_rule_source`). The panel never derives a path from a title — that is how
 * a setting would end up pointing at the wrong chapter.
 */

export type StoryFace = 'entities' | 'relationships' | 'facts' | 'threads' | 'memory' | 'history';

export type StoryWriteOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed';

export interface StoryFilters {
  kind: string;
  status: string;
  q: string;
}

interface StoryState {
  projectId: string | null;
  generation: number;
  face: StoryFace;
  filters: StoryFilters;
  entityTypes: EntityTypeOption[];
  relationTypes: { id: string; label?: string }[];
  entities: StoryEntityRow[];
  relationships: StoryRelationshipRow[];
  facts: StoryFactRow[];
  threads: StoryThreadRow[];
  loading: boolean;
  /** The fact whose status change is still waiting for an answer — one write at a time. */
  patchingFact: string | null;
  /** Why a list is empty when the server never answered, as opposed to genuinely empty. */
  detail: string;
  /** The last thing the author did here, in their terms — including where it landed. */
  notice: string | null;
  setFace: (face: StoryFace) => void;
  setFilters: (patch: Partial<StoryFilters>) => void;
  load: (projectId: string) => Promise<void>;
  addEntity: (args: { kind: string; name: string; summary?: string }) => Promise<StoryWriteOutcome>;
  patchEntity: (entityId: string, patch: { summary?: string; status?: string }) => Promise<StoryWriteOutcome>;
  addRelationship: (args: { source_entity_id: string; target_entity_id: string; relation_type: string }) => Promise<StoryWriteOutcome>;
  addFact: (args: {
    subject_entity_id: string;
    predicate: string;
    object_entity_id?: string;
    object_value?: string;
    status?: string;
  }) => Promise<StoryWriteOutcome>;
  patchFact: (factId: string, patch: { status: string }) => Promise<StoryWriteOutcome>;
  addThread: (args: { title: string; summary?: string; entityIds?: string[] }) => Promise<StoryWriteOutcome>;
  sourceOf: (row: StoryEntityRow) => string | null;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

export const useStoryStore = create<StoryState>()((set, get) => {
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  const faceListing = async (projectId: string, state: StoryState) => {
    // 记忆面与历史面各有自己的所有者（`state/memory` / `state/history` + 它们的服务），
    // 这里不代它们读，也不假装读到空的。
    if (state.face === 'memory' || state.face === 'history') return null;
    if (state.face === 'entities') return fetchEntities(projectId, state.filters);
    if (state.face === 'relationships') return fetchRelationships(projectId, {});
    if (state.face === 'facts') return fetchFacts(projectId, {});
    return fetchThreads(projectId, {});
  };

  return {
    projectId: null,
    generation: 0,
    face: 'entities',
    filters: { kind: '', status: 'active', q: '' },
    entityTypes: [],
    relationTypes: [],
    entities: [],
    relationships: [],
    facts: [],
    threads: [],
    loading: false,
    patchingFact: null,
    detail: '',
    notice: null,

    // A face's receipt belongs to that face: leaving it on screen would put 设定's
    // "已写入 人物.md" under the author's feet while they are reading 历史.
    setFace: (face) => set({ face, notice: null }),

    setFilters: (patch) => set((state) => ({ filters: { ...state.filters, ...patch } })),

    load: async (projectId) => {
      const generation = get().generation + 1;
      set({
        projectId,
        generation,
        loading: true,
        detail: '',
      });
      const state = get();
      const types = await Promise.all([fetchEntityTypes(projectId), fetchRelationTypes(projectId)]);
      if (!mine(projectId, generation)) return;
      set({
        entityTypes: types[0].kind === 'ok' ? types[0].types : [],
        relationTypes: types[1].kind === 'ok' ? types[1].types : [],
      });
      const listing = await faceListing(projectId, state);
      if (!mine(projectId, generation)) return;
      set({ loading: false });
      if (listing === null) return;
      if (listing.kind !== 'ok') {
        set({ detail: listing.kind === 'failed' ? listing.detail : '读取失败' });
        return;
      }
      if ('entities' in listing) set({ entities: listing.entities });
      if ('relationships' in listing) set({ relationships: listing.relationships });
      if ('facts' in listing) set({ facts: listing.facts });
      if ('threads' in listing) set({ threads: listing.threads });
    },

    addEntity: async (args) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await createEntity(projectId, { ...args, aliases: [] });
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这一条没有被收下：${result.message}`
              : result.kind === 'unauthorized'
                ? '登录状态已失效，这一条没有送达。'
                : '这一条没有送达。',
        });
        return result.kind;
      }
      // The row comes back from the server, so the list stays a server answer.
      set((state) => ({
        entities: [result.row, ...state.entities.filter((row) => row.id !== result.row.id)],
        notice: result.sync?.path
          ? `已写入 ${result.sync.path}（结构化索引与那份文档一起更新）。`
          : '已写入结构化索引；这份设定还没有对应的文档段落。',
      }));
      return 'ok';
    },

    patchEntity: async (entityId, patch) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await updateEntity(projectId, entityId, patch);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({ notice: result.kind === 'refused' ? `这一条没有被收下：${result.message}` : '这一条没有送达。' });
        return result.kind;
      }
      set((state) => ({
        entities: state.entities.map((row) => (row.id === result.row.id ? result.row : row)),
        notice: null,
      }));
      return 'ok';
    },

    addRelationship: async (args) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await createRelationship(projectId, args);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这条关系没有被收下：${result.message}`
              : '这条关系没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        relationships: [result.row, ...state.relationships.filter((row) => row.id !== result.row.id)],
        notice: '这条关系已经登记。',
      }));
      return 'ok';
    },

    addFact: async (args) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await createFact(projectId, args);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这一条没有被收下：${result.message}`
              : result.kind === 'unauthorized'
                ? '登录状态已失效，这一条没有送达。'
                : '这一条没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        facts: [result.row, ...state.facts.filter((row) => row.id !== result.row.id)],
        notice: result.sync?.path
          ? `已写入 ${result.sync.path}（结构化索引与那份文档一起更新）。`
          : '已写入结构化索引；这一条还没有对应的文档段落。',
      }));
      return 'ok';
    },

    patchFact: async (factId, patch) => {
      const { projectId, facts } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const current = facts.find((row) => row.id === factId);
      if (!current) return 'failed';
      // 前置条件是这一行自己的 revision：别的行改了不影响这一行。
      set({ patchingFact: factId });
      const result = await patchFactRequest(projectId, factId, patch, current.revision_id);
      if (!mine(projectId, generation)) return 'failed';
      set({ patchingFact: null });
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这一条没有改成 ${patch.status}：${result.message}`
              : result.kind === 'not-found'
                ? '这一条已经不在了，列表里的那一行先去掉。'
                : '这一条没有送达。',
        });
        if (result.kind === 'not-found') {
          set((state) => ({ facts: state.facts.filter((row) => row.id !== factId) }));
        }
        return result.kind;
      }
      set((state) => ({
        facts: state.facts.map((row) => (row.id === result.row.id ? result.row : row)),
        notice: `这一条已记为「${result.row.status}」。`,
      }));
      return 'ok';
    },

    addThread: async (args) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await createThread(projectId, args);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这条伏笔没有被收下：${result.message}`
              : '这条伏笔没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        threads: [result.row, ...state.threads.filter((row) => row.id !== result.row.id)],
        notice: result.sync?.path
          ? `已写入 ${result.sync.path}（结构化索引与那份文档一起更新）。`
          : '已写入结构化索引；这条伏笔还没有对应的文档段落。',
      }));
      return 'ok';
    },

    sourceOf: (row) => storyDocumentPath(row),

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        face: 'entities',
        filters: { kind: '', status: 'active', q: '' },
        entityTypes: [],
        relationTypes: [],
        entities: [],
        relationships: [],
        facts: [],
        threads: [],
        loading: false,
        patchingFact: null,
        detail: '',
        notice: null,
      })),
  };
});
