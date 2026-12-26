import { create } from 'zustand';

import {
  createDelivery,
  listDeliveries,
  previewDelivery,
  type DeliveryArtifact,
  type DeliveryPreview,
  type DeliveryPublicationMetadata,
} from '../services/delivery';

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
  format: string;
  /** 空数组 = 整本；非空 = 只导这几章（2026-12-08 选章导出）。 */
  selectedChapterIds: string[];
  publicationMetadata: DeliveryPublicationMetadata;
  preview: DeliveryPreview | null;
  artifacts: DeliveryArtifact[];
  loading: boolean;
  creating: boolean;
  detail: string;
  notice: string | null;
  setNotice: (notice: string | null) => void;
  setFormat: (format: string) => void;
  setSelectedChapterIds: (chapterIds: string[]) => void;
  setPublicationMetadata: (patch: Partial<DeliveryPublicationMetadata>) => void;
  load: (projectId: string) => Promise<void>;
  create: () => Promise<DeliveryOutcome>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

export const useDeliveryStore = create<DeliveryState>()((set, get) => {
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  return {
    projectId: null,
    generation: 0,
    format: 'markdown',
    selectedChapterIds: [],
    publicationMetadata: {},
    preview: null,
    artifacts: [],
    loading: false,
    creating: false,
    detail: '',
    notice: null,

    setNotice: (notice) => set({ notice }),

    setFormat: (format) => set({ format }),

    setSelectedChapterIds: (chapterIds) => set({ selectedChapterIds: chapterIds }),

    setPublicationMetadata: (patch) =>
      set((state) => ({
        publicationMetadata: { ...state.publicationMetadata, ...patch },
      })),

    load: async (projectId) => {
      const generation = get().generation + 1;
      const format = get().format;
      const selectedChapterIds = get().selectedChapterIds;
      set({ projectId, generation, loading: true, detail: '' });
      // 空选择 = 整本：**不传**第三个参数（不是传 undefined），调用形状与没有选章功能时一致。
      const scope = selectedChapterIds.length ? [selectedChapterIds] as const : [] as const;
      const [preview, list] = await Promise.all([
        previewDelivery(projectId, format, ...scope),
        listDeliveries(projectId),
      ]);
      if (!mine(projectId, generation)) return;
      set({ loading: false });
      if (preview.kind !== 'ok' || list.kind !== 'ok') {
        const problem = preview.kind === 'failed' ? preview.detail : list.kind === 'failed' ? list.detail : '读取失败';
        set({ detail: preview.kind === 'refused' ? preview.message : problem });
        return;
      }
      set({ preview: preview.preview, artifacts: list.artifacts });
    },

    create: async () => {
      const { projectId, format, preview, selectedChapterIds, publicationMetadata } = get();
      if (!projectId || !preview) return 'failed';
      if (preview.status !== 'ready') {
        // 服务器会自己再算一次 preflight；界面不替它猜"这次也许可以"。
        set({ notice: '预检还没通过，先生成不了交付文件。' });
        return 'refused';
      }
      const generation = get().generation;
      set({ creating: true });
      const hasMeta = Boolean(
        publicationMetadata.title?.trim() ||
        publicationMetadata.author?.trim() ||
        publicationMetadata.description?.trim() ||
        publicationMetadata.coverPath?.trim(),
      );
      const result = await createDelivery(
        projectId,
        format,
        selectedChapterIds.length ? selectedChapterIds : undefined,
        hasMeta ? publicationMetadata : undefined,
      );
      if (!mine(projectId, generation)) return 'failed';
      set({ creating: false });
      if (result.kind === 'refused') {
        set({ notice: `服务器没有生成这一份：${result.message}` });
        return 'refused';
      }
      if (result.kind !== 'ok') {
        set({ notice: '生成请求没有送达，先别当它成功了。' });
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

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        format: 'markdown',
        preview: null,
        artifacts: [],
        loading: false,
        creating: false,
        detail: '',
        notice: null,
      })),
  };
});
