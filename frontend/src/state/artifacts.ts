import { create } from 'zustand';

import {
  applyArtifact,
  fetchArtifact,
  fetchArtifactPage,
  previewArtifactApply,
  reviseArtifact,
  type AgentArtifactRow,
  type ArtifactPlacement,
} from '../services/agent';
import { newOperationId, readDocument } from '../services/documents';

/**
 * The reviewable objects a session produced (T15) and the one way they reach a file
 * (T16, main plan §7.3).
 *
 * Nothing here writes text by hand: an apply sends versions plus one operation id and the
 * server reads the stored bytes. The store keeps that id per artifact until the answer
 * says the attempt is over, because retrying a lost answer with a new id would write the
 * chapter twice.
 */

const PAGE_SIZE = 20;

export type ReviseOutcome =
  | 'ok'
  | 'conflict'
  | 'not-editable'
  | 'invalid'
  | 'precondition-required'
  | 'not-found'
  | 'unauthorized'
  | 'failed';

/** The controlled answer set (C-AR-11) in the casing this app uses elsewhere. */
export type ApplyOutcome =
  | 'applied'
  | 'already-applied'
  | 'not-staged'
  | 'stale-version'
  | 'incomplete'
  | 'awaiting-target'
  | 'integrity'
  | 'stale'
  | 'outcome-unknown'
  | 'target-missing'
  | 'bad-placement'
  | 'precondition-required'
  | 'invalid'
  | 'not-found'
  | 'unauthorized'
  | 'failed';

export type TargetOutcome = 'ok' | 'not-bound' | 'truncated' | 'unauthorized' | 'failed';

/** `'refused'` means the server answered that an apply would be refused; the reason is in `previews`. */
export type CompareOutcome = TargetOutcome | 'refused' | 'not-found' | 'precondition-required';

/** The write the server would perform, or the refusal it would answer with. */
export type PreviewEntry =
  | { kind: 'ready'; placement: ArtifactPlacement; writtenText: string; targetVersion: string }
  | { kind: 'refused'; status: string; detail: string };

export const PLACEMENT_LABEL: Record<ArtifactPlacement, string> = {
  splice: '替换你所引用的那一段',
  append: '追加到文档末尾',
  replace: '替换整篇文档',
};

/** The target as it read at the moment the author looked: what a CAS claim is measured on. */
export interface TargetRead {
  artifactId: string;
  documentId: string;
  path: string;
  content: string;
  fingerprint: string;
}

export interface ArtifactsState {
  projectId: string | null;
  sessionId: string | null;
  generation: number;
  status: 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';
  detail: string;
  /**
   * What the author's last action meant, kept across the re-read it triggers. Writing it
   * into `detail` instead would wipe the explanation the moment the fresh page arrives,
   * which is exactly when the author needs to read it.
   */
  notice: string | null;
  rows: AgentArtifactRow[];
  nextCursor: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  /** Bodies are fetched one at a time: a list is not a way to move every answer. */
  bodies: Record<string, AgentArtifactRow>;
  loadingBody: string | null;
  revising: string | null;
  /** Target reads, keyed by artifact. A card with no read has nothing to compare or apply. */
  targets: Record<string, TargetRead>;
  loadingTarget: string | null;
  /** The server-computed write per artifact; absent until the author opens 对比. */
  previews: Record<string, PreviewEntry>;
  previewing: string | null;
  applying: string | null;
  /** The operation id an unfinished apply attempt still owns, per artifact. */
  pendingApply: Record<string, string>;

  load: (projectId: string, sessionId: string) => Promise<void>;
  loadMore: () => Promise<void>;
  openBody: (projectId: string, sessionId: string, artifactId: string) => Promise<void>;
  recordRecoveryContinuation: (artifact: AgentArtifactRow) => void;
  readTarget: (projectId: string, sessionId: string, artifactId: string) => Promise<TargetOutcome>;
  compare: (projectId: string, sessionId: string, artifactId: string) => Promise<CompareOutcome>;
  revise: (
    projectId: string,
    sessionId: string,
    artifactId: string,
    patch: Parameters<typeof reviseArtifact>[3],
  ) => Promise<ReviseOutcome>;
  apply: (
    projectId: string,
    sessionId: string,
    artifactId: string,
    args: { artifactVersion: number; targetVersion?: string | null },
  ) => Promise<ApplyOutcome>;
  /** Called for each durable `artifact_*` frame the open session receives. */
  noteArtifactEvent: (sessionId: string, type: string) => void;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

const base = {
  projectId: null,
  sessionId: null,
  generation: 0,
  status: 'idle',
  detail: '',
  rows: [] as AgentArtifactRow[],
  nextCursor: null,
  hasMore: false,
  loadingMore: false,
  notice: null as string | null,
  bodies: {} as Record<string, AgentArtifactRow>,
  loadingBody: null,
  revising: null,
  targets: {} as Record<string, TargetRead>,
  loadingTarget: null,
  previews: {} as Record<string, PreviewEntry>,
  previewing: null,
  applying: null,
  pendingApply: {} as Record<string, string>,
} satisfies Partial<ArtifactsState>;

/** Drop one entry from a per-artifact map without mutating the stored one. */
function without<T>(map: Record<string, T>, key: string): Record<string, T> {
  const next = { ...map };
  delete next[key];
  return next;
}

/** Answers that close an attempt: the server said no, so the id is spent. */
const REFUSALS: Partial<Record<ApplyOutcome, string>> = {
  'already-applied': '这份成果已经应用过了；要再写一次，先精修出一个新版本。',
  'not-staged': '这份成果已经不在待审阅状态，不能应用。',
  'stale-version': '成果已经修订过，你审阅的那一版作废了。',
  incomplete: '未完成的流式内容不能应用。',
  'awaiting-target': '这份成果还没有绑定目标文档，先修订并选定要写入的文档。',
  integrity: '成果正文与记录的指纹不符，已拒绝写入。',
  'target-missing': '目标文档不在了，成果保持待审阅。',
  'bad-placement': '这份成果认不出可写入的落点（没有引用区间，或落点不是被引用的那一版），已拒绝写入。',
};

export const useArtifactsStore = create<ArtifactsState>()((set, get) => {
  const mine = (projectId: string, sessionId: string) => {
    const state = get();
    return state.projectId === projectId && state.sessionId === sessionId;
  };

  const putRow = (artifact: AgentArtifactRow) =>
    set((state) => ({
      rows: state.rows.some((row) => row.artifact_id === artifact.artifact_id)
        ? state.rows.map((row) => (row.artifact_id === artifact.artifact_id ? artifact : row))
        : [...state.rows, artifact],
    }));

  async function fetchInto(projectId: string, sessionId: string, cursor?: string | null) {

    const generation = get().generation;
    const result = await fetchArtifactPage(projectId, sessionId, { limit: PAGE_SIZE, cursor });
    // A page that arrives after the author switched sessions or projects belongs to a
    // view nobody is looking at.
    if (get().generation !== generation || !mine(projectId, sessionId)) return result;
    if (result.kind === 'unauthorized') {
      set({ status: 'unauthorized', detail: '' });
      return result;
    }
    if (result.kind === 'failed') {
      set({ status: 'failed', detail: result.detail });
      return result;
    }
    set((state) => ({
      status: 'ready',
      detail: '',
      rows: cursor ? [...state.rows, ...result.artifacts] : result.artifacts,
      nextCursor: result.nextCursor,
      hasMore: result.hasMore,
      loadingMore: false,
    }));
    return result;
  }

  return {
    ...base,

    reset: () => set((state) => ({ ...base, generation: state.generation + 1 })),

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    load: async (projectId, sessionId) => {
      const state = get();
      if (state.projectId === projectId && state.sessionId === sessionId && state.status === 'loading') return;
      // A re-read of the session already on screen keeps the explanation of what the
      // author just did; moving to another session clears it with everything else.
      const sameView = state.projectId === projectId && state.sessionId === sessionId;
      set((current) => ({
        ...base,
        projectId,
        sessionId,
        generation: current.generation + 1,
        status: 'loading',
        notice: sameView ? current.notice : null,
      }));
      await fetchInto(projectId, sessionId);
    },

    loadMore: async () => {
      const { projectId, sessionId, nextCursor, loadingMore } = get();
      if (!projectId || !sessionId || !nextCursor || loadingMore) return;
      set({ loadingMore: true });
      await fetchInto(projectId, sessionId, nextCursor);
    },

    openBody: async (projectId, sessionId, artifactId) => {
      if (get().bodies[artifactId] || get().loadingBody === artifactId) return;
      const generation = get().generation;
      set({ loadingBody: artifactId });
      const result = await fetchArtifact(projectId, sessionId, artifactId);
      if (get().generation !== generation || !mine(projectId, sessionId)) return;
      set({ loadingBody: null });
      if (result.kind === 'ok') set((state) => ({ bodies: { ...state.bodies, [artifactId]: result.artifact } }));
      else set({ detail: result.kind === 'failed' ? result.detail : result.kind });
    },

    recordRecoveryContinuation: (artifact) => set((state) => {
      const currentBody = state.bodies[artifact.artifact_id];
      return {
        rows: state.rows.some((row) => row.artifact_id === artifact.artifact_id)
          ? state.rows.map((row) => row.artifact_id === artifact.artifact_id ? artifact : row)
          : [...state.rows, artifact],
        ...(currentBody
          ? { bodies: { ...state.bodies, [artifact.artifact_id]: { ...currentBody, ...artifact, content: currentBody.content } } }
          : {}),
      };
    }),

    readTarget: async (projectId, sessionId, artifactId) => {
      const known = get().targets[artifactId];
      if (known) return 'ok';
      const row = get().rows.find((item) => item.artifact_id === artifactId);
      if (!row?.target_document_id) {
        set({ notice: '这份成果还没有绑定目标文档，只能阅读。' });
        return 'not-bound';
      }
      const generation = get().generation;
      set({ loadingTarget: artifactId });
      const result = await readDocument(projectId, row.target_document_id);
      if (get().generation !== generation || !mine(projectId, sessionId)) return 'failed';
      set({ loadingTarget: null });
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'unauthorized'
              ? '登录状态已失效，请重新登录后再读取目标文档。'
              : `读不到目标文档：${result.detail}`,
        });
        return result.kind === 'unauthorized' ? 'unauthorized' : 'failed';
      }
      if (result.truncated) {
        // Applying a body against a partial read of the target would be a CAS claim
        // built on half the file, so the comparison and the write both stay closed.
        set({ notice: '目标文档过长，只返回了摘要，无法在此比较。请在文档标签里打开它。' });
        return 'truncated';
      }
      set((state) => ({
        notice: null,
        targets: {
          ...state.targets,
          [artifactId]: {
            artifactId,
            documentId: row.target_document_id as string,
            path: result.path,
            content: result.content,
            fingerprint: result.fingerprint,
          },
        },
      }));
      return 'ok';
    },

    compare: async (projectId, sessionId, artifactId) => {
      const read = await get().readTarget(projectId, sessionId, artifactId);
      if (read !== 'ok') return read;
      const row = get().rows.find((item) => item.artifact_id === artifactId);
      const target = get().targets[artifactId];
      if (!row || !target) return 'failed';
      const generation = get().generation;
      set({ previewing: artifactId });
      const result = await previewArtifactApply(projectId, sessionId, artifactId, {
        artifactVersion: row.artifact_version,
        targetVersion: target.fingerprint,
      });
      if (get().generation !== generation) return 'failed';
      set({ previewing: null });
      if (result.kind === 'failed' || result.kind === 'unauthorized') {
        set({ detail: result.kind === 'failed' ? result.detail : '' });
        return result.kind;
      }
      if (result.kind === 'not-found' || result.kind === 'precondition-required') return result.kind;
      if (result.status === 'ready') {
        set((state) => ({
          previews: {
            ...state.previews,
            [artifactId]: {
              kind: 'ready' as const,
              placement: result.placement,
              writtenText: result.writtenText,
              targetVersion: result.targetVersion,
            },
          },
        }));
        return 'ok';
      }
      set((state) => ({
        previews: { ...state.previews, [artifactId]: { kind: 'refused', status: result.status, detail: result.detail } },
      }));
      return 'refused';
    },

    revise: async (projectId, sessionId, artifactId, patch) => {
      const result = await reviseArtifact(projectId, sessionId, artifactId, patch);
      set({ revising: null });
      if (!mine(projectId, sessionId)) return 'failed';
      if (result.kind === 'ok') {
        set((state) => ({
          rows: state.rows.map((row) => (row.artifact_id === artifactId ? result.artifact : row)),
          bodies: { ...state.bodies, [artifactId]: result.artifact },
          // A new version is a different write: the server has to compute it again.
          previews: without(state.previews, artifactId),
          notice: null,
        }));
        return 'ok';
      }
      if (result.kind === 'conflict') {
        // Someone else changed it: re-read the page so the author revises what is really
        // there, not what they remembered.
        set({ notice: '这份成果已经被改过，正在读取最新版本。' });
        void get().load(projectId, sessionId);
        return 'conflict';
      }
      if (result.kind === 'not-editable') {
        set({ notice: '这份成果已经定稿或废弃，不能再改写。' });
        return 'not-editable';
      }
      if (result.kind === 'invalid') {
        set({ notice: result.message || result.code });
        return 'invalid';
      }
      if (result.kind === 'precondition-required') return 'precondition-required';
      if (result.kind === 'not-found') return 'not-found';
      if (result.kind === 'unauthorized') return 'unauthorized';
      set({ detail: result.detail });
      return 'failed';
    },

    apply: async (projectId, sessionId, artifactId, args) => {
      const held = get().pendingApply[artifactId];
      const requestId = held ?? newOperationId();
      // An answer for a view nobody is looking at must not be written into it, but the
      // id stays held: it is still the only id this attempt may be retried with.
      const generation = get().generation;
      if (!held) set((state) => ({ pendingApply: { ...state.pendingApply, [artifactId]: requestId } }));
      set({ applying: artifactId });
      const result = await applyArtifact(projectId, sessionId, artifactId, {
        artifactVersion: args.artifactVersion,
        requestId,
        targetVersion: args.targetVersion ?? null,
      });
      if (get().generation !== generation) {
        set({ applying: null });
        return 'failed';
      }
      const finish = (patch: Partial<ArtifactsState>, outcome: ApplyOutcome) => {
        set({ applying: null, ...patch });
        return outcome;
      };
      const spent = () => {
        const next = { ...get().pendingApply };
        delete next[artifactId];
        return next;
      };

      if (result.kind === 'failed' || result.kind === 'unauthorized') {
        // Never delivered, or delivered to a server that would not say: keep the id.
        return finish(
          {
            notice:
              result.kind === 'unauthorized'
                ? '登录状态已失效，这次应用没有被送达，成果仍是待审阅。'
                : '这次应用没有送达，成果仍是待审阅。再点一次会用同一个请求号，不会多写一遍。',
          },
          result.kind,
        );
      }
      if (result.kind !== 'ok') {
        return finish({ notice: `这次应用没有被受理（${result.kind}）。` }, result.kind);
      }

      const outcome = result.status.replace(/_/g, '-') as ApplyOutcome;
      if (outcome === 'applied') {
        if (result.artifact) putRow(result.artifact);
        return finish(
          {
            notice: result.replayed ? '这一笔已经写过，服务器按同一个请求号回放，没有第二次写入。' : null,
            pendingApply: spent(),
            previews: without(get().previews, artifactId),
          },
          'applied',
        );
      }
      if (outcome === 'outcome-unknown') {
        return finish(
          {
            notice: `这一笔写入的结果未确认（${result.detail || 'journal still running'}）。成果保持待审阅，重试会用同一个请求号。`,
          },
          outcome,
        );
      }
      if (outcome === 'stale') {
        // The read this was measured against is by definition no longer the target:
        // drop it so the author compares against what is there now.
        set((state) => ({
          targets: without(state.targets, artifactId),
          previews: without(state.previews, artifactId),
        }));
        return finish(
          { notice: result.detail || '目标文档已经被改过，先重新对比再决定。', pendingApply: spent() },
          outcome,
        );
      }
      if (outcome === 'stale-version') {
        // The card must not keep offering a version that no longer exists: re-read, and
        // let the author review what is actually stored.
        void get().load(projectId, sessionId);
        return finish({ notice: REFUSALS[outcome], pendingApply: spent() }, outcome);
      }
      return finish({ notice: REFUSALS[outcome] || result.detail || null, pendingApply: spent() }, outcome);
    },

    noteArtifactEvent: (sessionId, type) => {
      const state = get();
      if (state.sessionId !== sessionId) return;
      if (type !== 'artifact_staged' && type !== 'artifact_revised' && type !== 'recovery_candidate_continued') return;
      void get().load(state.projectId as string, sessionId);
    },
  };
});

/** Rows belonging to one turn, in the order they were produced. */
export function artifactsForTurn(rows: readonly AgentArtifactRow[], turnId: string): AgentArtifactRow[] {
  return rows.filter((row) => row.turn_id === turnId);
}

export const artifactKindLabel = (kind: string): string =>
  ({
    assistant_answer: '回答',
    chapter_continuation: '续写',
    passage_rewrite: '局部重写',
    continuity_report: '连续性报告',
    outline: '大纲',
    draft: '正文草稿',
    audit: '审校',
  })[kind] ?? kind;
