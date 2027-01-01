import { authorErrorDetail } from '../lib/authorLabels';
import { create } from 'zustand';

import {
  createDelivery,
  listDeliveries,
  previewDelivery,
  type DeliveryArtifact,
  type DeliveryPreview,
  type DeliveryPublicationMetadata,
} from '../services/delivery';
import { fetchStoryProject } from '../services/retrieval';
import {
  hasAnyPublicationMeta, readPublication, savePublication, storePublication, type PublicationSaveState,
} from './deliveryPublication';

/**
 * The delivery face (T18 第 4 步).
 *
 * Preflight is the product: the panel shows the server's own `ready`/`blocked` verdict and
 * its issue codes, and 生成 is only offered when that verdict says ready. A delivery is a
 * new artifact file, not a mutation of the manuscript, so there is no CAS here — but there
 * is also no claim of success until the row comes back.
 */

export type DeliveryOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed';

interface DeliveryState {
  projectId: string | null;
  generation: number;
  focusTarget: {
    projectId: string;
    chapterId?: string;
    issue?: string;
    token: number;
  } | null;
  setFocusTarget: (projectId: string, target: { chapterId?: string; issue?: string }) => void;
  clearFocusTarget: () => void;
  format: string;
  allowDrafts: boolean;
  /** 空数组 = 整本；非空 = 只导这几章（2026-12-08 选章导出）。 */
  selectedChapterIds: string[];
  publicationMetadata: DeliveryPublicationMetadata;
  publicationSaveState: PublicationSaveState;
  retryPublicationSave: () => void;
  preview: DeliveryPreview | null;
  artifacts: DeliveryArtifact[];
  historyFailed: boolean;
  loading: boolean;
  creating: boolean;
  detail: string;
  notice: string | null;
  setNotice: (notice: string | null) => void;
  setFormat: (format: string) => void;
  setAllowDrafts: (allowDrafts: boolean) => void;
  setSelectedChapterIds: (chapterIds: string[]) => void;
  setPublicationMetadata: (patch: Partial<DeliveryPublicationMetadata>) => void;
  load: (projectId: string) => Promise<void>;
  create: () => Promise<DeliveryOutcome>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

export const useDeliveryStore = create<DeliveryState>()((set, get) => {
  // Changing the preview must not discard a generation already submitted.
  // Leaving the book invalidates both, even when the same book is reopened.
  let session = 0;
  let editedFields: DeliveryPublicationMetadata = {};
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  const persist = (project: string, values: DeliveryPublicationMetadata, patch: DeliveryPublicationMetadata) => {
    set({ publicationMetadata: values, publicationSaveState: 'saving' });
    savePublication(project, values, patch, status => {
      if (get().projectId === project) set({ publicationSaveState: status });
    });
  };

  function hydrate(project: string, owner: number, local: DeliveryPublicationMetadata) {
    void fetchStoryProject(project).then(res => {
      if (owner !== session || res.kind !== 'ok' || res.project.id !== project) return;
      const pub = res.project.publication;
      if (!pub) return;
      const remote: DeliveryPublicationMetadata = {
        title: pub.title, author: pub.author, description: pub.description,
        language: pub.language || 'zh-CN', coverPath: pub.cover_path,
      };
      if (hasAnyPublicationMeta(remote)) {
        const values = { ...remote, ...editedFields };
        storePublication(project, values, readPublication(project).pending);
        set({ publicationMetadata: values });
      } else if (hasAnyPublicationMeta(local) && !Object.keys(editedFields).length) {
        // Migrate a legacy local-only record once, never retry a failed write automatically.
        persist(project, local, local);
      }
    }).catch(() => {});
  }

  return {
    projectId: null,
    generation: 0,
    focusTarget: null,
    format: 'markdown',
    allowDrafts: false,
    selectedChapterIds: [],
    publicationMetadata: {},
    publicationSaveState: 'idle',
    preview: null,
    artifacts: [],
    historyFailed: false,
    loading: false,
    creating: false,
    detail: '',
    notice: null,

    setNotice: (notice) => set({ notice }),

    setFocusTarget: (projectId, target) =>
      set({
        focusTarget: {
          projectId,
          ...target,
          token: (get().focusTarget?.token ?? 0) + 1,
        },
      }),

    clearFocusTarget: () => set({ focusTarget: null }),

    setFormat: (format) => set({ format, preview: null }),

    setAllowDrafts: (allowDrafts) => set({ allowDrafts, preview: null }),

    setSelectedChapterIds: (chapterIds) => set({ selectedChapterIds: chapterIds, preview: null }),

    setPublicationMetadata: (patch) => {
      const { projectId, publicationMetadata } = get();
      if (!projectId) return;
      editedFields = { ...editedFields, ...patch };
      persist(projectId, { ...publicationMetadata, ...patch }, patch);
    },

    retryPublicationSave: () => {
      const { projectId, publicationMetadata, publicationSaveState } = get();
      if (!projectId || publicationSaveState !== 'failed') return;
      const pending = readPublication(projectId).pending;
      persist(projectId, publicationMetadata, Object.keys(pending).length ? pending : editedFields);
    },

    load: async (projectId) => {
      const previous = get().projectId;
      if (previous && previous !== projectId) get().reset();
      const generation = get().generation + 1;
      const { format, allowDrafts, selectedChapterIds, artifacts } = get();
      if (previous !== projectId) {
        const local = readPublication(projectId);
        editedFields = local.pending;
        set({ projectId, publicationMetadata: local.values, publicationSaveState: local.status });
        hydrate(projectId, ++session, local.values);
      }
      set({ generation, preview: null, loading: true, detail: '' });
      // 空选择 = 整本：**不传**第三个参数（不是传 undefined），调用形状与没有选章功能时一致。
      const [preview, list] = await Promise.all([
        allowDrafts
          ? previewDelivery(projectId, format, selectedChapterIds.length ? selectedChapterIds : undefined, true)
          : selectedChapterIds.length
            ? previewDelivery(projectId, format, selectedChapterIds)
            : previewDelivery(projectId, format),
        listDeliveries(projectId),
      ]);
      if (!mine(projectId, generation)) return;
      if (list.kind === 'ok') {
        const additions = get().artifacts.filter(row =>
          !artifacts.some(old => old.id === row.id) && !list.artifacts.some(next => next.id === row.id));
        set({ artifacts: [...additions, ...list.artifacts] });
      }
      set({ loading: false, historyFailed: list.kind !== 'ok' });
      if (preview.kind !== 'ok' || list.kind !== 'ok') {
        const problem = preview.kind === 'failed' ? preview.detail : list.kind === 'failed' ? list.detail : '读取失败';
        set({ detail: preview.kind === 'refused' ? preview.message : problem });
        return;
      }
      set({ preview: preview.preview });
    },

    create: async () => {
      const { projectId, format, allowDrafts, preview, selectedChapterIds, publicationMetadata } = get();
      if (!projectId || !preview || get().loading || get().creating) return 'failed';
      if (preview.status !== 'ready') {
        // 服务器会自己再算一次 preflight；界面不替它猜"这次也许可以"。
        set({ notice: '预检还没通过，先生成不了交付文件。' });
        return 'refused';
      }
      const owner = session;
      set({ creating: true });
      const hasMeta = hasAnyPublicationMeta(publicationMetadata);
      const result = allowDrafts
        ? await createDelivery(
            projectId,
            format,
            selectedChapterIds.length ? selectedChapterIds : undefined,
            hasMeta ? publicationMetadata : undefined,
            true,
          )
        : await createDelivery(
            projectId,
            format,
            selectedChapterIds.length ? selectedChapterIds : undefined,
            hasMeta ? publicationMetadata : undefined,
          );
      if (session !== owner || get().projectId !== projectId) return 'failed';
      set({ creating: false });
      if (result.kind === 'refused') {
        set({ notice: `未生成交付文件：${authorErrorDetail(result.message)}` });
        return 'refused';
      }
      if (result.kind !== 'ok') {
        set({ notice: '暂时无法确认文件是否生成。请先查看交付记录，核对「已生成的交付文件」后再决定是否重试。' });
        return result.kind;
      }
      set((state) => ({
        artifacts: [result.artifact, ...state.artifacts.filter((item) => item.id !== result.artifact.id)],
        notice: `已生成交付文件（${result.artifact.format}，${result.artifact.chapterCount} 章）。`,
      }));
      return 'ok';
    },

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    reset: () => {
      session++;
      editedFields = {};
      set((state) => ({
        publicationMetadata: {},
        publicationSaveState: 'idle',
        projectId: null,
        generation: state.generation + 1,
        focusTarget: null,
        format: 'markdown',
        allowDrafts: false,
        selectedChapterIds: [],
        preview: null,
        artifacts: [],
        historyFailed: false,
        loading: false,
        creating: false,
        detail: '',
        notice: null,
      }));
    },
  };
});
