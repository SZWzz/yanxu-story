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
import { fetchStoryProject, saveStoryProject } from '../services/retrieval';

/**
 * The delivery face (T18 第 4 步).
 *
 * Preflight is the product: the panel shows the server's own `ready`/`blocked` verdict and
 * its issue codes, and 生成 is only offered when that verdict says ready. A delivery is a
 * new artifact file, not a mutation of the manuscript, so there is no CAS here — but there
 * is also no claim of success until the row comes back.
 */

export type DeliveryOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed';

const PUB_META_STORAGE_PREFIX = 'yanxu.delivery.pubmeta.v1:';

function readStoredPublicationMetadata(projectId: string): DeliveryPublicationMetadata {
  if (typeof window === 'undefined' || !window.localStorage) return {};
  try {
    const raw = window.localStorage.getItem(`${PUB_META_STORAGE_PREFIX}${projectId}`);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, unknown> | null;
    if (!parsed || typeof parsed !== 'object') return {};
    const next: DeliveryPublicationMetadata = {};
    if (typeof parsed.title === 'string') next.title = parsed.title;
    if (typeof parsed.author === 'string') next.author = parsed.author;
    if (typeof parsed.description === 'string') next.description = parsed.description;
    if (typeof parsed.language === 'string') next.language = parsed.language;
    if (typeof parsed.coverPath === 'string') next.coverPath = parsed.coverPath;
    return next;
  } catch {
    return {};
  }
}

function writeStoredPublicationMetadata(projectId: string | null, metadata: DeliveryPublicationMetadata): void {
  if (!projectId || typeof window === 'undefined' || !window.localStorage) return;
  try {
    window.localStorage.setItem(`${PUB_META_STORAGE_PREFIX}${projectId}`, JSON.stringify(metadata));
  } catch {
    /* ignore storage quota / private mode failures */
  }
}

function hasAnyPublicationMeta(meta: DeliveryPublicationMetadata): boolean {
  return Boolean(
    meta.title?.trim()
    || meta.author?.trim()
    || meta.description?.trim()
    || meta.coverPath?.trim(),
  );
}

let pubMetaSaveTimer: ReturnType<typeof setTimeout> | null = null;

function scheduleSavePublicationMetadata(projectId: string | null, metadata: DeliveryPublicationMetadata): void {
  if (!projectId) return;
  if (pubMetaSaveTimer) clearTimeout(pubMetaSaveTimer);
  pubMetaSaveTimer = setTimeout(() => {
    void saveStoryProject(projectId, {
      publication: {
        title: metadata.title ?? '',
        author: metadata.author ?? '',
        description: metadata.description ?? '',
        language: metadata.language || 'zh-CN',
        cover_path: metadata.coverPath ?? '',
      },
    }).catch(() => {});
  }, 250);
}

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
  preview: DeliveryPreview | null;
  artifacts: DeliveryArtifact[];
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
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  return {
    projectId: null,
    generation: 0,
    focusTarget: null,
    format: 'markdown',
    allowDrafts: false,
    selectedChapterIds: [],
    publicationMetadata: {},
    preview: null,
    artifacts: [],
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

    setPublicationMetadata: (patch) =>
      set((state) => {
        const next = { ...state.publicationMetadata, ...patch };
        writeStoredPublicationMetadata(state.projectId, next);
        scheduleSavePublicationMetadata(state.projectId, next);
        return { publicationMetadata: next };
      }),

    load: async (projectId) => {
      const generation = get().generation + 1;
      const format = get().format;
      const allowDrafts = get().allowDrafts;
      const selectedChapterIds = get().selectedChapterIds;
      const isNewProject = get().projectId !== projectId;
      const localMeta = isNewProject
        ? readStoredPublicationMetadata(projectId)
        : get().publicationMetadata;
      set({ projectId, generation, publicationMetadata: localMeta, loading: true, detail: '' });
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
      set({ loading: false });
      if (preview.kind !== 'ok' || list.kind !== 'ok') {
        const problem = preview.kind === 'failed' ? preview.detail : list.kind === 'failed' ? list.detail : '读取失败';
        set({ detail: preview.kind === 'refused' ? preview.message : problem });
        return;
      }
      set({ preview: preview.preview, artifacts: list.artifacts });

      if (isNewProject) {
        void fetchStoryProject(projectId).then((res) => {
          if (!mine(projectId, generation) || res.kind !== 'ok') return;
          const serverPub = res.project.publication;
          if (!serverPub) return;
          const serverMeta: DeliveryPublicationMetadata = {
            title: serverPub.title,
            author: serverPub.author,
            description: serverPub.description,
            language: serverPub.language || 'zh-CN',
            coverPath: serverPub.cover_path,
          };
          if (hasAnyPublicationMeta(serverMeta)) {
            writeStoredPublicationMetadata(projectId, serverMeta);
            set({ publicationMetadata: serverMeta });
          } else if (hasAnyPublicationMeta(localMeta)) {
            // One-time automatic migration from localStorage -> story.sqlite3
            scheduleSavePublicationMetadata(projectId, localMeta);
          }
        }).catch(() => {});
      }
    },

    create: async () => {
      const { projectId, format, allowDrafts, preview, selectedChapterIds, publicationMetadata } = get();
      if (!projectId || !preview) return 'failed';
      if (preview.status !== 'ready') {
        // 服务器会自己再算一次 preflight；界面不替它猜"这次也许可以"。
        set({ notice: '预检还没通过，先生成不了交付文件。' });
        return 'refused';
      }
      const generation = get().generation;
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
      if (!mine(projectId, generation)) return 'failed';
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

    reset: () =>
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        focusTarget: null,
        format: 'markdown',
        allowDrafts: false,
        selectedChapterIds: [],
        preview: null,
        artifacts: [],
        loading: false,
        creating: false,
        detail: '',
        notice: null,
      })),
  };
});
