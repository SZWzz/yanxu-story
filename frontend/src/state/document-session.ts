import { create } from "zustand";
import {
  beginEditorDocumentSave,
  completeEditorDocumentSave,
  createEditorDocument,
  failEditorDocumentSave,
  updateEditorDocument,
  type EditorDocumentRequest,
  type EditorDocumentState,
} from "@app/domain/editor-document";

/**
 * 文档会话：**当前文档的唯一事实源**。
 *
 * 硬规则（设计 §8.2，本模块存在的理由）：
 *
 * 1. **当前文档绝不进 query cache。** 本模块**不 import `@tanstack/react-query`**
 *    （`document-session.test.ts` 里有一条读源码的结构断言钉住这一点）。
 *    `projectKeys.note(projectId, path)` 那把键是**保留位**：本切片用不到它，因为正文
 *    根本不经过 React Query——`DocumentSurface` 在打开时调一次 `documentService.read`
 *    并把结果交给本 store。若这里改成「用 query 拿正文」，就精确重现了设计记录在案的
 *    丢字路径：保存 → revision 变化 → 重新拉取 → 覆盖作者的缓冲区。
 * 2. **状态机只有一份**：`domain/editor-document.ts` 的搬运 reducer。本 store 不实现
 *    自己的（更弱的）迟到响应判定——CAS 由 `completeEditorDocumentSave` 的
 *    `documentRefId` + `editVersion` 守卫承担，本模块只是把「被拒绝」翻译成
 *    「什么都不改」（`next === entry.document`）。
 * 3. **每个 (projectId, path) 一份状态**：切走再切回不丢稿；项目的隔离是结构性的
 *    （key 里含 projectId，跨项目串稿构造不出来）。
 */

/** 会话级状态：reducer 之外只多两件事——「打开中/打开失败」与「保存失败的分档」。 */
export type DocumentStatus =
  /** 已请求打开，正文尚未到达（不渲染可编辑的正文）。 */
  | "loading"
  /** 已就绪、未编辑（打开的是干净文档）。 */
  | "ready"
  /** 有未保存的修改（含「保存期间又打字」）。 */
  | "unsaved"
  /** 有一次保存**正对应当前草稿**在飞。 */
  | "saving"
  /** 已保存，且当前草稿与已保存版本一致。 */
  | "saved"
  /** 保存失败（有可读原因）。 */
  | "error"
  /** 保存结果未知（例如超时/断连后无法判定服务端是否落盘）——不伪造成成功。 */
  | "unknown";

export type SaveFailureStatus = "error" | "unknown";

export type DocumentEntry = {
  readonly key: string;
  readonly projectId: string;
  readonly path: string;
  /** 正文状态机；`null` = 还没读到正文（打开中或打开失败）。 */
  readonly document: EditorDocumentState | null;
  /** 打开失败的原因（`document` 为 null 时可能有值）。 */
  readonly openError: unknown;
  /** 保存失败的分档；只有 `failSave` 会写它，其余动作都会清掉。 */
  readonly saveStatus: SaveFailureStatus | null;
};

/** 正在飞的保存。它只用于**判定状态**（是否仍在对应当前草稿），CAS 由 reducer 负责。 */
type PendingSave = { key: string; request: EditorDocumentRequest } | null;

/** `getActive()` 的投影形态：给人读的（测试、命令式调用），不是订阅用的。 */
export type ActiveDocument = {
  key: string;
  projectId: string;
  path: string;
  /** 作者当前缓冲区。 */
  draft: string;
  /** 服务端已确认的正文。 */
  savedContent: string;
  dirty: boolean;
  status: DocumentStatus;
  sourceRevision: string | null;
  saving: boolean;
  editVersion: number;
  savedVersion: number;
  /** 打开失败或保存失败的原因（给 UI 取可读文案）。 */
  error: unknown;
};

export type DocumentSessionState = {
  entries: Map<string, DocumentEntry>;
  /** 当前文档的 key（`''` = 没有打开文档）。 */
  activeKey: string;
  pending: PendingSave;

  /**
   * 请求打开一篇文档（**尚不知道正文**）。树里点一行就走这里：它立刻把该文档变成当前
   * 文档，于是编辑面能显示「打开中」，而正文由 `DocumentSurface` 的副作用读一次后经
   * `open()` 填进来。
   */
  requestOpen: (projectId: string, path: string) => void;
  /**
   * 正文到达（或已在会话里）：建立/填充该文档的状态。
   *
   * **该 key 已有正文时直接返回，只切换当前文档**——这是「切走再切回不丢稿」的那条规则，
   * 也是「保存后重取不得覆盖缓冲区」的会话级实现。
   */
  open: (projectId: string, path: string, content: string, revisionId?: string | null) => void;
  /** 打开失败：记录原因。**已有正文的文档不受影响**（迟到的失败不得把好文档拖成错误态）。 */
  failOpen: (projectId: string, path: string, error: unknown) => void;
  edit: (content: string) => void;
  /** 捕获当前草稿并返回 CAS 凭据；调用方拿它去 `documentService.save`。无文档时返回 null。 */
  beginSave: () => { request: EditorDocumentRequest } | null;
  completeSave: (
    request: EditorDocumentRequest,
    result: { revisionId?: string | null } | null | undefined,
  ) => void;
  failSave: (error: unknown, status?: SaveFailureStatus) => void;
  /** 只清当前文档，**不删 Map 里的状态**（切回来仍是同一份草稿）。 */
  close: () => void;
  getActive: () => ActiveDocument | null;
  /** 仅测试用：清空全部会话状态。 */
  resetForTests: () => void;
};

/** 项目作用域隔离的**唯一**来源：key 里必须含 projectId。 */
export function documentKey(projectId: string, path: string): string {
  return `${projectId}::${path}`;
}

/**
 * 旧版 `loadNote` 写出的 URL 形态（`app.js:10660-10668`）：去掉 `.md`，再**逐段**
 * `encodeURIComponent`（逐段是必须的——整条路径编码会把 `/` 变成 `%2F`，深链接就还原不回来了）。
 */
export function noteUrl(path: string): string {
  return `/${path.replace(".md", "").split("/").map(encodeURIComponent).join("/")}`;
}

/**
 * 深链接/前进后退还原：把 `location.pathname` 还原成笔记路径（`''` = 没有打开任何文档）。
 *
 * 「带扩展名 = 真实资源」这条判定与 `vite.app.config.mjs` 的深链接改写规则**同形**
 * （那侧是 `hasExtension`）。少了它，刷新 `/app.html` 会把入口页当成一篇叫
 * `app.html.md` 的笔记去读——一条旧版不存在的请求，而且必然 404。
 */
export function notePathFromLocation(pathname: string): string {
  const raw = pathname.startsWith("/") ? pathname.slice(1) : pathname;
  if (!raw) return "";
  let decoded: string;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    // 坏编码不猜：宁可不打开，也不能打开一篇错的文档。
    return "";
  }
  const first = decoded.split("/")[0];
  if (first === "api" || first === "assets" || first === "static") return "";
  // 旧版 `loadItemFromURL` 接受带 `.md` 的 URL（mkdocs/Zensical 集成），这里原样保留；
  // 其余带扩展名的路径是真实资源，不是笔记。
  if (/\.md$/i.test(decoded)) return decoded;
  if (/\.[^/]+$/.test(decoded)) return "";
  return `${decoded}.md`;
}

/**
 * 会话状态 → 展示状态。**纯函数**（订阅方拿 entry 引用，状态在这里现算）。
 *
 * 顺序是有意的，三条都比较过：
 * - `saveStatus` 先于 `dirty`：保存失败时草稿仍然是脏的，但 UI 必须显示「失败」；
 * - `pending` 与当前 `editVersion` 比对：保存期间作者又打字时，那次保存已经**不对应**当前
 *   草稿了，状态必须是「未保存」而不是「保存中」（否则迟到响应会把 UI 拨回保存中，
 *   然后永远停在那里——r**ejected 的完成不会清掉 reducer 的 `saving` 标志**）；
 * - `savedVersion > 0` 才叫「已保存」：刚打开、没动过的文档是「就绪」，不是「已保存」。
 */
export function documentStatus(entry: DocumentEntry, pending: PendingSave = null): DocumentStatus {
  if (entry.openError) return "error";
  if (!entry.document) return "loading";
  if (entry.saveStatus) return entry.saveStatus;
  if (pending && pending.key === entry.key && pending.request.editVersion === entry.document.editVersion) {
    return "saving";
  }
  if (entry.document.dirty) return "unsaved";
  return entry.document.savedVersion > 0 ? "saved" : "ready";
}

/** React 订阅用的选择器：返回 **entry 引用**（稳定的），不是每次新建的投影对象。 */
export const selectActive = (state: DocumentSessionState): DocumentEntry | null =>
  state.activeKey ? state.entries.get(state.activeKey) ?? null : null;

/**
 * 订阅**状态**（字符串，天然稳定）。它把 `pending` 也纳入判定，因此订阅方拿到的
 * `saving` 一定与「这次保存是否仍对应当前草稿」一致——若改成在组件里自己拼，
 * 迟早会漏掉 `pending`，于是被 CAS 拒绝的响应会把 UI 永远留在「保存中」。
 */
export const selectActiveStatus = (state: DocumentSessionState): DocumentStatus => {
  const entry = selectActive(state);
  return entry ? documentStatus(entry, state.pending) : "loading";
};

function activeEntry(state: DocumentSessionState): DocumentEntry | null {
  return selectActive(state);
}

function withEntry(
  entries: Map<string, DocumentEntry>,
  key: string,
  entry: DocumentEntry,
): Map<string, DocumentEntry> {
  const next = new Map(entries);
  next.set(key, entry);
  return next;
}

function blankEntry(projectId: string, path: string): DocumentEntry {
  return {
    key: documentKey(projectId, path),
    projectId,
    path,
    document: null,
    openError: null,
    saveStatus: null,
  };
}

export const useDocumentSessionStore = create<DocumentSessionState>((set, get) => ({
  entries: new Map<string, DocumentEntry>(),
  activeKey: "",
  pending: null,

  requestOpen: (projectId, path) => {
    if (!projectId || !path) return;
    const key = documentKey(projectId, path);
    const current = get();
    if (current.activeKey === key && current.entries.has(key)) return; // 幂等：重复点同一篇不重建
    const entry = current.entries.get(key) ?? blankEntry(projectId, path);
    set({ entries: withEntry(current.entries, key, entry), activeKey: key, pending: null });
  },

  open: (projectId, path, content, revisionId = null) => {
    const key = documentKey(projectId, path);
    const current = get();
    const entry = current.entries.get(key) ?? blankEntry(projectId, path);
    if (entry.document) {
      // 已有正文：只切当前文档，**绝不覆盖**（这条就是「保存后重取不得覆盖缓冲区」）。
      set({
        activeKey: key,
        pending: current.activeKey === key ? current.pending : null,
      });
      return;
    }
    const document = createEditorDocument({
      documentRefId: key,
      chapterId: path,
      snapshot: { body: content },
      sourceRevision: revisionId ?? null,
    });
    set({
      entries: withEntry(current.entries, key, { ...entry, document, openError: null, saveStatus: null }),
      activeKey: key,
      // 建立文档的那一刻不可能有保存在飞（没有正文就没法 beginSave）。
      pending: null,
    });
  },

  failOpen: (projectId, path, error) => {
    const key = documentKey(projectId, path);
    const current = get();
    const entry = current.entries.get(key) ?? blankEntry(projectId, path);
    if (entry.document) return; // 已有正文：迟到的失败不得把它拖成错误态
    set({
      entries: withEntry(current.entries, key, {
        ...entry,
        openError: error ?? new Error("打开文档失败"),
        saveStatus: null,
      }),
      // 与 `open` 对称：打开失败也是「这篇文档成为当前文档」，否则错误没有承载它的表面
      // （编辑面按 activeKey 渲染，不同步设置就等于把失败静默丢掉）。
      activeKey: key,
    });
  },

  edit: (content) => {
    const current = get();
    const entry = activeEntry(current);
    if (!entry?.document) return;
    const document = updateEditorDocument(entry.document, { body: content });
    // `updateEditorDocument` 会清掉 `saveError`，因此失败分档也要一起清：
    // 作者一动笔，「上一次保存失败」就不再是当前状态。
    set({ entries: withEntry(current.entries, entry.key, { ...entry, document, saveStatus: null }) });
  },

  beginSave: () => {
    const current = get();
    const entry = activeEntry(current);
    if (!entry?.document) return null;
    const { state, request } = beginEditorDocumentSave(entry.document);
    set({
      entries: withEntry(current.entries, entry.key, { ...entry, document: state, saveStatus: null }),
      pending: { key: entry.key, request },
    });
    return { request };
  },

  completeSave: (request, result) => {
    const current = get();
    const entry = activeEntry(current);
    if (!entry?.document) return;
    const document = completeEditorDocumentSave(
      entry.document,
      request,
      result?.revisionId ?? null,
    );
    // CAS 早退：reducer 原样返回入参 ⇒ 这份响应不属于当前草稿（迟到、或别的文档）。
    // **一个字都不改**，包括状态：把 pending 清掉会把「保存中」变成「已保存」。
    if (document === entry.document) return;
    const settled = current.pending?.request === request ? null : current.pending;
    set({
      entries: withEntry(current.entries, entry.key, { ...entry, document, saveStatus: null }),
      pending: settled,
    });
  },

  failSave: (error, status = "error") => {
    const current = get();
    const entry = activeEntry(current);
    if (!entry?.document) return;
    const document = failEditorDocumentSave(entry.document, error);
    set({
      entries: withEntry(current.entries, entry.key, { ...entry, document, saveStatus: status }),
      pending: null,
    });
  },

  close: () => set({ activeKey: "", pending: null }),

  getActive: () => {
    const state = get();
    const entry = selectActive(state);
    if (!entry) return null;
    const document = entry.document;
    return {
      key: entry.key,
      projectId: entry.projectId,
      path: entry.path,
      draft: document ? String(document.snapshot.body ?? "") : "",
      savedContent: document ? String(document.committedSnapshot.body ?? "") : "",
      dirty: document ? document.dirty : false,
      status: documentStatus(entry, state.pending),
      sourceRevision: document ? document.sourceRevision : null,
      saving: document ? document.saving : false,
      editVersion: document ? document.editVersion : 0,
      savedVersion: document ? document.savedVersion : 0,
      error: entry.openError ?? document?.saveError ?? null,
    };
  },

  resetForTests: () => set({ entries: new Map<string, DocumentEntry>(), activeKey: "", pending: null }),
}));
