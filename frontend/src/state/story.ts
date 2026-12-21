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
  patchRelationship as patchRelationshipRequest,
  patchThread as patchThreadRequest,
  storyDocumentPath,
  updateEntity,
  type EntityTypeOption,
  type StoryRelationTypeOption,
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

export type StoryFace = 'entities' | 'relationships' | 'facts' | 'threads' | 'memory' | 'history' | 'time' | 'workflows';
const ENTITY_PAGE_SIZE = 50;
const STORY_LIST_PAGE_SIZE = 50;

export type StoryWriteOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed' | 'unknown-outcome';
export type StoryCommitOutcome = StoryWriteOutcome | 'unknown-outcome';

export interface StoryFilters {
  kind: string;
  status: string;
  q: string;
}

/**
 * “打开这条资料”的跨栏请求。图谱这类别的面只能提出请求，选中与读取仍归故事资料面所有：
 * 它已经有“列表里没有就去服务端取一次”的路径，不在这里重写第二份。
 */
export interface EntityOpenRequest {
  entityId: string;
  token: number;
}

interface StoryState {
  projectId: string | null;
  generation: number;
  face: StoryFace;
  filters: StoryFilters;
  entityTypes: EntityTypeOption[];
  relationTypes: StoryRelationTypeOption[];
  entities: StoryEntityRow[];
  entitiesHasMore: boolean;
  entityOffset: number;
  loadingMoreEntities: boolean;
  listHasMore: boolean;
  listOffset: number;
  loadingMoreList: boolean;
  relationships: StoryRelationshipRow[];
  facts: StoryFactRow[];
  threads: StoryThreadRow[];
  loading: boolean;
  /** The fact whose status change is still waiting for an answer — one write at a time. */
  patchingFact: string | null;
  /** The story line whose author-confirmed Story Commit is still pending. */
  patchingThread: string | null;
  /** Why a list is empty when the server never answered, as opposed to genuinely empty. */
  detail: string;
  /** The last thing the author did here, in their terms — including where it landed. */
  notice: string | null;
  /** 别的面（如图谱）说“打开这条资料”；由故事资料面消费，消费后立即清空。 */
  entityOpenRequest: EntityOpenRequest | null;
  requestEntityOpen: (entityId: string) => void;
  clearEntityOpenRequest: (token: number) => void;
  setFace: (face: StoryFace) => void;
  setFilters: (patch: Partial<StoryFilters>) => void;
  load: (projectId: string) => Promise<void>;
  searchEntities: (projectId: string) => Promise<void>;
  loadMoreEntities: () => Promise<boolean>;
  loadMoreList: () => Promise<boolean>;
  addEntity: (args: { kind: string; name: string; summary?: string }) => Promise<StoryWriteOutcome>;
  patchEntity: (
    entityId: string,
    patch: { name?: string; summary?: string; status?: string },
    expectedRevisionId?: string,
  ) => Promise<StoryWriteOutcome>;
  addRelationship: (args: { source_entity_id: string; target_entity_id: string; relation_type: string }) => Promise<StoryWriteOutcome>;
  patchRelationship: (
    relationship: StoryRelationshipRow,
    patch: Partial<Pick<StoryRelationshipRow, 'relation_type' | 'status' | 'confidence' | 'visibility' | 'notes' | 'valid_from' | 'valid_to'>>,
  ) => Promise<StoryWriteOutcome>;
  addFact: (args: {
    subject_entity_id: string;
    predicate: string;
    object_entity_id?: string;
    object_value?: string;
    status?: string;
  }) => Promise<StoryWriteOutcome>;
  patchFact: (factId: string, patch: { status: string }) => Promise<StoryWriteOutcome>;
  addThread: (args: {
    title: string;
    summary?: string;
    entityIds?: string[];
    payoffMinChapter?: number | null;
    payoffMaxChapter?: number | null;
    payoffPriority?: string;
    threadKind?: string;
  }) => Promise<StoryWriteOutcome>;
  patchThread: (
    threadId: string,
    patch: {
      title?: string;
      summary?: string;
      status?: string;
      entityIds?: string[];
      chapterIds?: string[];
      payoffMinChapter?: number | null;
      payoffMaxChapter?: number | null;
      payoffPriority?: string;
      threadKind?: string;
    },
    message: string,
  ) => Promise<StoryCommitOutcome>;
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
    if (state.face === 'memory' || state.face === 'history' || state.face === 'time' || state.face === 'workflows') return null;
    if (state.face === 'entities') {
      return fetchEntities(projectId, { ...state.filters, limit: ENTITY_PAGE_SIZE, offset: 0 });
    }
    if (state.face === 'relationships') {
      return fetchRelationships(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: 0 });
    }
    if (state.face === 'facts') return fetchFacts(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: 0 });
    return fetchThreads(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: 0 });
  };

  return {
    projectId: null,
    generation: 0,
    face: 'entities',
    filters: { kind: '', status: 'active', q: '' },
    entityTypes: [],
    relationTypes: [],
    entities: [],
    entitiesHasMore: false,
    entityOffset: 0,
    loadingMoreEntities: false,
    listHasMore: false,
    listOffset: 0,
    loadingMoreList: false,
    relationships: [],
    facts: [],
    threads: [],
    loading: false,
    patchingFact: null,
    patchingThread: null,
    detail: '',
    notice: null,
    entityOpenRequest: null,

    // A face's receipt belongs to that face: leaving it on screen would put 设定's
    // "已写入 人物.md" under the author's feet while they are reading 历史.
    setFace: (face) => set({ face, notice: null }),

    setFilters: (patch) => set((state) => ({ filters: { ...state.filters, ...patch } })),

    load: async (projectId) => {
      const previousProjectId = get().projectId;
      const generation = get().generation + 1;
      set({
        projectId,
        generation,
        loading: true,
        detail: '',
        loadingMoreEntities: false,
        loadingMoreList: false,
        listHasMore: false,
        listOffset: 0,
        entitiesHasMore: false,
        entityOffset: 0,
        ...(previousProjectId === projectId ? {} : {
          entities: [], relationships: [], facts: [], threads: [],
        }),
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
      if ('entities' in listing) set({
        entities: listing.entities,
        entityOffset: listing.entities.length,
        entitiesHasMore: listing.hasMore ?? listing.entities.length === ENTITY_PAGE_SIZE,
      });
      if ('relationships' in listing) set({
        relationships: listing.relationships,
        listOffset: listing.relationships.length,
        listHasMore: listing.hasMore ?? false,
      });
      if ('facts' in listing) set({
        facts: listing.facts,
        listOffset: listing.facts.length,
        listHasMore: listing.hasMore ?? false,
      });
      if ('threads' in listing) set({
        threads: listing.threads,
        listOffset: listing.threads.length,
        listHasMore: listing.hasMore ?? false,
      });
    },

    searchEntities: async (projectId) => {
      const generation = get().generation + 1;
      const filters = get().filters;
      set({
        projectId,
        generation,
        loading: true,
        loadingMoreEntities: false,
        entities: [],
        entityOffset: 0,
        entitiesHasMore: false,
        detail: '',
      });
      const result = await fetchEntities(projectId, {
        ...filters,
        limit: ENTITY_PAGE_SIZE,
        offset: 0,
      });
      if (!mine(projectId, generation)) return;
      set({ loading: false });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : '读取失败' });
        return;
      }
      set({
        entities: result.entities,
        entityOffset: result.entities.length,
        entitiesHasMore: result.hasMore ?? result.entities.length === ENTITY_PAGE_SIZE,
        detail: '',
      });
    },

    loadMoreEntities: async () => {
      const { projectId, generation, entityOffset, entitiesHasMore, loadingMoreEntities, filters } = get();
      if (!projectId || !entitiesHasMore || loadingMoreEntities) return false;
      const requestGeneration = generation + 1;
      set({ generation: requestGeneration, loadingMoreEntities: true, detail: '' });
      const result = await fetchEntities(projectId, {
        ...filters,
        limit: ENTITY_PAGE_SIZE,
        offset: entityOffset,
      });
      if (!mine(projectId, requestGeneration)) return false;
      set({ loadingMoreEntities: false });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : '读取失败' });
        return false;
      }
      set((state) => {
        const existing = new Set(state.entities.map((row) => row.id));
        const appended = result.entities.filter((row) => !existing.has(row.id));
        return {
          entities: [...state.entities, ...appended],
          entityOffset: entityOffset + result.entities.length,
          entitiesHasMore: result.hasMore ?? result.entities.length === ENTITY_PAGE_SIZE,
          detail: '',
        };
      });
      return result.entities.length > 0;
    },

    loadMoreList: async () => {
      const { projectId, generation, face, listOffset, listHasMore, loadingMoreList } = get();
      if (!projectId || !listHasMore || loadingMoreList
        || !['relationships', 'facts', 'threads'].includes(face)) return false;
      const requestGeneration = generation + 1;
      set({ generation: requestGeneration, loadingMoreList: true, detail: '' });
      const result = face === 'relationships'
        ? await fetchRelationships(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: listOffset })
        : face === 'facts'
          ? await fetchFacts(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: listOffset })
          : await fetchThreads(projectId, { limit: STORY_LIST_PAGE_SIZE, offset: listOffset });
      if (!mine(projectId, requestGeneration)) return false;
      set({ loadingMoreList: false });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : '读取失败' });
        return false;
      }
      const loadedCount = 'relationships' in result ? result.relationships.length
        : 'facts' in result ? result.facts.length : result.threads.length;
      if ('relationships' in result) {
        set((state) => {
          const existing = new Set(state.relationships.map((row) => row.id));
          const appended = result.relationships.filter((row) => !existing.has(row.id));
          return {
            relationships: [...state.relationships, ...appended],
            listOffset: listOffset + result.relationships.length,
            listHasMore: result.hasMore ?? false,
          };
        });
      } else if ('facts' in result) {
        set((state) => {
          const existing = new Set(state.facts.map((row) => row.id));
          const appended = result.facts.filter((row) => !existing.has(row.id));
          return {
            facts: [...state.facts, ...appended],
            listOffset: listOffset + result.facts.length,
            listHasMore: result.hasMore ?? false,
          };
        });
      } else {
        set((state) => {
          const existing = new Set(state.threads.map((row) => row.id));
          const appended = result.threads.filter((row) => !existing.has(row.id));
          return {
            threads: [...state.threads, ...appended],
            listOffset: listOffset + result.threads.length,
            listHasMore: result.hasMore ?? false,
          };
        });
      }
      return loadedCount > 0;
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
              : result.kind === 'unknown-outcome'
                ? '创建结果未知，请先重新读取资料核对，不要重复创建。'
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

    patchEntity: async (entityId, patch, expectedRevisionId) => {
      const { projectId, entities } = get();
      if (!projectId) return 'failed';
      const current = entities.find((row) => row.id === entityId);
      if (!current) return 'failed';
      const generation = get().generation;
      const result = await updateEntity(projectId, entityId, patch, expectedRevisionId ?? current.revision_id);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice: result.kind === 'refused'
            ? `这一条没有被收下：${result.message}`
            : result.kind === 'unknown-outcome'
              ? `保存结果未知，请先重新读取资料核对后再继续。${result.detail ? ` ${result.detail}` : ''}`
              : '这一条没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        entities: state.entities.map((row) => (row.id === result.row.id ? result.row : row)),
        notice: result.sync?.path
          ? `已保存，并同步到 ${result.sync.path}。`
          : result.sync
            ? '已保存到结构化索引；这条资料没有对应的文档段落。'
            : '已保存；服务器尚未返回文档同步状态。',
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
              : result.kind === 'unknown-outcome'
                ? '关系登记结果未知，请重新读取关系核对后再继续，暂不要重复登记。'
              : '这条关系没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        relationships: [result.row, ...state.relationships.filter((row) => row.id !== result.row.id)],
        notice: result.sync?.path
          ? `关系已登记，并同步到 ${result.sync.path}。`
          : result.sync
            ? '关系已登记到结构化索引；这条关系没有对应的文档段落。'
            : '关系已登记；服务器尚未返回文档同步状态。',
      }));
      return 'ok';
    },

    patchRelationship: async (relationship, patch) => {
      const { projectId } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await patchRelationshipRequest(
        projectId,
        relationship.id,
        patch,
        relationship.revision_id,
        relationship.updated_at,
      );
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice: result.kind === 'refused'
            ? `这条关系没有被保存：${result.message}`
            : result.kind === 'unknown-outcome'
              ? '关系保存结果未知，请重新读取核对后再继续，不要直接重试。'
              : result.kind === 'unauthorized'
                ? '登录状态已失效，这条关系没有送达。'
                : '这条关系没有送达。',
        });
        return result.kind;
      }
      set((state) => ({
        relationships: [result.row, ...state.relationships.filter((row) => row.id !== result.row.id)],
        notice: result.sync?.path
          ? `关系已保存，并同步到 ${result.sync.path}。`
          : result.sync
            ? '关系已保存到结构化索引；这条关系没有对应的文档段落。'
            : '关系已保存；服务器尚未返回文档同步状态。',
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

    patchThread: async (threadId, patch, message) => {
      const { projectId, threads } = get();
      if (!projectId) return 'failed';
      const generation = get().generation;
      const current = threads.find((row) => row.id === threadId);
      if (!current) return 'failed';
      if (!message.trim()) {
        set({ notice: '请写明这次故事线修改的提交说明。' });
        return 'refused';
      }
      set({ patchingThread: threadId });
      const result = await patchThreadRequest(
        projectId,
        threadId,
        patch,
        current.revision_id,
        current.updated_at,
        message.trim(),
      );
      if (!mine(projectId, generation)) return 'failed';
      set({ patchingThread: null });
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'unknown-outcome'
              ? '连接中断，故事线保存结果未知。请重新读取故事线与历史后再决定是否重试。'
              : result.kind === 'refused'
              ? `故事线没有保存：${result.message}`
              : result.kind === 'not-found'
                ? '这条故事线已经不在了，请重新读取。'
                : result.kind === 'unauthorized'
                  ? '登录状态已失效，这次故事线修改没有送达。'
                  : '故事线修改没有送达。',
        });
        if (result.kind === 'not-found') {
          set((state) => ({ threads: state.threads.filter((row) => row.id !== threadId) }));
        }
        return result.kind;
      }
      set((state) => ({
        threads: state.threads.map((row) => (row.id === result.row.id ? result.row : row)),
        notice: `故事线已保存；Story Commit ${result.storyCommit.id}（${result.storyCommit.message}）。`,
      }));
      return 'ok';
    },

    sourceOf: (row) => storyDocumentPath(row),

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    requestEntityOpen: (entityId) =>
      set((state) => ({ entityOpenRequest: { entityId, token: (state.entityOpenRequest?.token ?? 0) + 1 } })),

    // 先消费再打开：作者连点两次是一次打开，也不允许同一个请求反复触发读取。
    clearEntityOpenRequest: (token) =>
      set((state) => (state.entityOpenRequest?.token === token ? { entityOpenRequest: null } : {})),

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        face: 'entities',
        filters: { kind: '', status: 'active', q: '' },
        entityTypes: [],
        relationTypes: [],
        entities: [],
        entitiesHasMore: false,
        entityOffset: 0,
        loadingMoreEntities: false,
        relationships: [],
        facts: [],
        threads: [],
        loading: false,
        patchingFact: null,
        patchingThread: null,
        detail: '',
        notice: null,
        entityOpenRequest: null,
      })),
  };
});
