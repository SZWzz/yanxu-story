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
import { createApiClient } from "@app/services/api-client";
import { createDocumentService } from "@app/services/document-service";

/**
 * 文档会话：**当前文档的唯一事实源**。
 *
 * 硬规则（设计 §8.2，本模块存在的理由）：
 *
 * 1. **当前文档绝不进 query cache。** 本模块**不 import `@tanstack/react-query`**
 *    （`document-session.test.ts` 里有一条读源码的结构断言钉住这一点），正文的读取是
 *    一次性的 service 调用（`requestOpen` 里发起，见 `startRead`），结果只进本 store。
 *    `projectKeys.note(projectId, path)` 那把键是**保留位**：本切片用不到它，而且
 *    「不得有调用方」由一条扫描全部源码的断言钉住。若改成「用 query 拿正文」，就精确
 *    重现了设计记录在案的丢字路径：保存 → revision 变化 → 重新拉取 → 覆盖作者的缓冲区。
 * 2. **状态机只有一份**：`domain/editor-document.ts` 的搬运 reducer。本 store 不实现
 *    自己的（更弱的）迟到响应判定——CAS 由 `completeEditorDocumentSave` 的
 *    `documentRefId` + `editVersion` 守卫承担，本模块只是把「被拒绝」翻译成
 *    「什么都不改」（`next === entry.document`）。
 * 3. **每个 (projectId, path) 一份状态**：切走再切回不丢稿；项目的隔离是结构性的
 *    （key 里含 projectId，跨项目串稿构造不出来）。
 * 4. **读取由文档身份驱动，不由组件挂载驱动**：读取在 `requestOpen` 里发起（见该方法的
 *    说明）。组件渲染/卸载/重挂都不产生请求，因此不存在「切项目时拿旧路径去新项目里
 *    读同一篇笔记」的窗口，也不存在「同一篇文档重挂发第二次 GET」。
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
   * 打开一篇文档（**会话的唯一入口**）。树里点一行、首页点一张卡、深链接、前进后退都走它。
   *
   * 它做三件事：把该文档变成当前文档、按需建立条目、**并按文档身份发起读取**
   * （已有正文或已失败过就不重读）。读取的发起权放在这里而不是组件里，是这条不变量：
   * **请求由「打开哪篇文档」决定，与组件是否挂载无关**——组件渲染/卸载/重挂不发请求，
   * 于是也不存在「切项目时用旧路径去新项目读同一篇」的窗口。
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
  /**
   * 保存失败。**按请求归属**：`request.documentRefId` 不是当前文档时什么都不做——
   * 否则「A 的保存在飞 → 切到 B → A 失败」会把失败记到 B 头上（B 显示红色告警、
   * 挂起态被清掉），一个纯粹的跨文档渗漏。
   */
  failSave: (request: EditorDocumentRequest, error: unknown, status?: SaveFailureStatus) => void;
  /** 只清当前文档，**不删 Map 里的状态**（切回来仍是同一份草稿）。 */
  close: () => void;
  getActive: () => ActiveDocument | null;
  /** 仅测试用：清空全部会话状态与飞行中的读取。 */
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
  // 旧版 `loadItemFromURL`（`app.js:10748-10770`）先按**大小写不敏感**的方式判掉 `.md`，
  // 再把扩展名统一成小写拼回来（`decodedPath + '.md'`）。因此 `/开篇.MD` 必须还原成
  // `开篇.md`——保留原样会去找一台并不存在的 `开篇.MD`，深链接直接 404。
  if (/\.md$/i.test(decoded)) return `${decoded.slice(0, -3)}.md`;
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

/* ── 自动保存的防抖延时（旧版 /api/config） ─────────────────────────────────── */

/** 默认防抖延时：旧版 `CONFIG.AUTOSAVE_DELAY`（`app.js:5`），可被 `/api/config` 覆盖。 */
export const DEFAULT_AUTOSAVE_DELAY_MS = 1000;

let autosaveDelayMs = DEFAULT_AUTOSAVE_DELAY_MS;

/** 当前生效的防抖延时（毫秒）。自动保存按它排程。 */
export function getAutosaveDelayMs(): number {
  return autosaveDelayMs;
}

/**
 * 默认加载器是否已经跑过。
 *
 * 存在的理由：`app.html` 的挂载点是 StrictMode，挂载副作用会跑两遍，而旧版 `loadConfig()`
 * 在 boot 里**只调一次**（`app.js:1015`）。少了这道去重，启动时会打出**两条**
 * `GET /api/config`——一条旧版没有的重复请求。传入自定义 `load` 的调用方（测试）
 * 不受这道闸门影响，它们每次都要真的执行。
 */
let hydratedFromConfig = false;

/** 仅供测试：把防抖延时恢复成默认值，并允许下一次重新取配置。 */
export function resetAutosaveDelayForTests(): void {
  autosaveDelayMs = DEFAULT_AUTOSAVE_DELAY_MS;
  hydratedFromConfig = false;
}

const api = createApiClient();

function loadBackendConfig(): Promise<{ autosaveDelayMs?: unknown }> {
  return api.json<{ autosaveDelayMs?: unknown }>("/api/config");
}

/**
 * 从 `/api/config` 读防抖延时（旧版 `loadConfig()`，`app.js:1353-1370`：服务端已把
 * `autosaveDelayMs` 夹到合理区间，客户端只做「有限正数」的类型校验，否则保留默认值）。
 *
 * **必须在启动时调一次**（`WorkspaceMain` 的挂载副作用），不能懒取：懒取会把这条请求
 * 插进「打字」所在的录制窗口里，而旧版这一条发生在启动阶段、在窗口之外。
 *
 * `load` 是注入点（测试用）。配置读失败保留默认值——配置读不到不该让自动保存消失
 * （旧版同样是失败即回落）。
 */
export async function hydrateAutosaveDelay(
  load: () => Promise<{ autosaveDelayMs?: unknown }> = loadBackendConfig,
): Promise<void> {
  const usesDefaultLoader = load === loadBackendConfig;
  if (usesDefaultLoader) {
    if (hydratedFromConfig) return;
    hydratedFromConfig = true;
  }
  try {
    const config = await load();
    const value = config?.autosaveDelayMs;
    if (typeof value === "number" && Number.isFinite(value) && value > 0) {
      autosaveDelayMs = value;
    }
  } catch {
    // 保留默认值。读不到配置不该让自动保存消失（旧版同样是失败即回落）。
    if (usesDefaultLoader) hydratedFromConfig = false; // 下次挂载再试一次
  }
}

/* ── 正文的读取（一次性 service 调用，按文档身份发起） ──────────────────────── */

export type DocumentReadResult = { content: string; revisionId?: string | null };

/**
 * 这里把同一个 service 工厂再实例化一次，而不是引 `features/workspace/hooks.ts`：
 * 那会让 state 层依赖 features 层，也会把 react-query 拉进正文的读写路径（本模块的
 * 结构断言正是在钉这一点）。`api-client` 无状态，多一个实例不是第二个数据源。
 */
const documentService = createDocumentService(createApiClient());

function defaultRead(projectId: string, path: string): Promise<DocumentReadResult> {
  return documentService.read(projectId, path);
}

let readDocument: (projectId: string, path: string) => Promise<DocumentReadResult> = defaultRead;

/** 仅供测试：替换读取实现，避免单测发真实网络请求。 */
export function setDocumentReaderForTests(
  reader: (projectId: string, path: string) => Promise<DocumentReadResult>,
): void {
  readDocument = reader;
}

/** 仅供测试：恢复默认读取实现。 */
export function resetDocumentReaderForTests(): void {
  readDocument = defaultRead;
}

/**
 * 同键读取去重（只在飞行期间）。
 *
 * 要挡的是：StrictMode 下深链接那条挂载副作用会跑两遍（两次 `requestOpen`），而旧版
 * 一次打开只发一条 `GET /api/notes/<path>`。响应落地即从表里删除，因此后来的打开
 * （A → B → A）仍然各发一条，与旧版一致。
 */
const inflightReads = new Map<string, Promise<DocumentReadResult>>();

function startRead(key: string, projectId: string, path: string): void {
  const existing = inflightReads.get(key);
  const promise = existing ?? readDocument(projectId, path);
  if (!existing) {
    inflightReads.set(key, promise);
    const settle = () => {
      if (inflightReads.get(key) === promise) inflightReads.delete(key);
    };
    // 两条分支都要接：只接成功分支会让失败在控制台里变成 unhandled rejection。
    void promise.then(settle, settle);
  }
  promise.then(
    (result) => applyReadResult(key, projectId, path, result),
    (error) => applyOpenFailure(key, projectId, path, error),
  );
}

/** 建/填一份正文状态；已有正文时返回 null（**绝不覆盖草稿**）。 */
function entriesWithDocument(
  state: DocumentSessionState,
  projectId: string,
  path: string,
  content: string,
  revisionId: string | null,
): Map<string, DocumentEntry> | null {
  const key = documentKey(projectId, path);
  const entry = state.entries.get(key) ?? blankEntry(projectId, path);
  if (entry.document) return null;
  const document = createEditorDocument({
    documentRefId: key,
    chapterId: path,
    snapshot: { body: content },
    sourceRevision: revisionId,
  });
  return withEntry(state.entries, key, { ...entry, document, openError: null, saveStatus: null });
}

/**
 * 读取结果落地：**只认自己的 key**，而且**绝不改 `activeKey`**。
 *
 * 第二条是承重的：作者打开 A、随即切到 B，A 的响应回来时不能把当前文档拨回 A——
 * 那样「切走」白做，B 的编辑面还会被 A 的内容顶掉。只有**主动**的 `open()`
 * （有人显式要打开一篇文档）才切当前文档；被动的读取结果不切。
 */
function applyReadResult(
  key: string,
  projectId: string,
  path: string,
  result: DocumentReadResult,
): void {
  const state = useDocumentSessionStore.getState();
  const entry = state.entries.get(key);
  if (!entry || entry.document) return; // 已有正文 ⇒ 丢弃（草稿优先）
  const entries = entriesWithDocument(state, projectId, path, result.content, result.revisionId ?? null);
  if (entries) useDocumentSessionStore.setState({ entries });
}

/** 读取失败落地：同样不切当前文档（失败的读取不得把别处的文档变成错误态）。 */
function applyOpenFailure(key: string, projectId: string, path: string, error: unknown): void {
  const state = useDocumentSessionStore.getState();
  const entry = state.entries.get(key) ?? blankEntry(projectId, path);
  if (entry.document) return;
  useDocumentSessionStore.setState({
    entries: withEntry(state.entries, key, {
      ...entry,
      openError: error ?? new Error("打开文档失败"),
      saveStatus: null,
    }),
  });
}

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
    const entry = current.entries.get(key);
    if (entry?.document || entry?.openError) {
      // 已有正文（或已经试过并失败）：只切当前文档，**不重读**。这既是「切走再切回不丢稿」，
      // 也是「同一篇文档卸载重挂不发第二次 GET」——读取不由挂载驱动，自然只发一次。
      set({ activeKey: key, pending: current.activeKey === key ? current.pending : null });
      return;
    }
    set({
      entries: withEntry(current.entries, key, entry ?? blankEntry(projectId, path)),
      activeKey: key,
      pending: current.activeKey === key ? current.pending : null,
    });
    // 读取在此发起：它属于**这篇文档**（key），与任何组件的挂载/卸载无关。
    startRead(key, projectId, path);
  },

  open: (projectId, path, content, revisionId = null) => {
    const key = documentKey(projectId, path);
    const current = get();
    const entries = entriesWithDocument(current, projectId, path, content, revisionId ?? null);
    if (!entries) {
      // 已有正文：只切当前文档，**绝不覆盖**（这条就是「保存后重取不得覆盖缓冲区」）。
      set({ activeKey: key, pending: current.activeKey === key ? current.pending : null });
      return;
    }
    set({
      entries,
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

  failSave: (request, error, status = "error") => {
    const current = get();
    const entry = activeEntry(current);
    // 请求归属：只认「当前文档 + 同属这份 request」。别的文档的失败什么都不做——
    // 记到当前文档头上就是那条跨文档渗漏（B 显示红色告警、挂起态被清掉），
    // 而 B 的草稿根本没有发生任何事。
    if (!entry?.document || request?.documentRefId !== entry.key) return;
    const document = failEditorDocumentSave(entry.document, error);
    set({
      entries: withEntry(current.entries, entry.key, { ...entry, document, saveStatus: status }),
      pending: current.pending?.key === entry.key ? null : current.pending,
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

  resetForTests: () => {
    // 飞行中的读取表是**模块级**的（不在 state 里），`set` 清不掉它：漏了这一行，
    // 上一条用例留下的未落地 promise 会被下一条用例的同一篇文档复用，
    // 于是「这次打开读了什么」变成取决于上一条用例的随机事实。
    inflightReads.clear();
    set({ entries: new Map<string, DocumentEntry>(), activeKey: "", pending: null });
  },
}));
