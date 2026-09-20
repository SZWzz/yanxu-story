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
import { ApiError, createApiClient } from "@app/services/api-client";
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
 * 5. **失败可重试**：`requestOpen` 对「已经失败过」的文档**重新发起读取**（旧版每次
 *    `loadNote` 都 fetch）。只有「同一篇正在飞」时才去重——那是给 StrictMode 的深链接
 *    effect 用的。
 * 6. **保存与自动保存各只有一条路径**：`saveNow()` 同时服务手动与自动保存；
 *    自动保存是**一个** store 级定时器（旧版 `saveTimeout` 的单变量形状），
 *    它在触发时保存**当时活动的那篇**。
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
  /**
   * **旧版 `currentNote` 的对应物**：最后一个「有正文、且成为过活动文档」的 key。
   *
   * 存在的唯一理由是自动保存的回落（见 `scheduleAutosave`）：旧版 `loadNote` 是
   * `await response.json()` **之后**才改 `currentNote`（`app.js:10621`），所以「打开另一篇、
   * 而那一篇还没读到」的窗口里，`saveNote()` 保存的仍是**上一篇**。用 Map 的迭代顺序代替
   * 是错的——`withEntry` 是 `new Map(entries).set(...)`，**Map 的顺序是首次插入顺序**，
   * 重新打开一个已有条目不会改变它的位置，于是「最后一个」会退化成「最后首次打开的那个」，
   * 与「上一个活动文档」在**两个以上候选**时分歧（分歧的后果正是回落想防的那件事：
   * 上一篇的最后几笔改动没被冲刷，而定时器已经被消费掉了）。
   */
  lastActiveWithDocument: string;
  pending: PendingSave;

  /**
   * 打开一篇文档（**会话的唯一入口**）。树里点一行、首页点一张卡、深链接、前进后退都走它。
   *
   * 它做三件事：把该文档变成当前文档、按需建立条目、**并按文档身份发起读取**
   * （已有正文就不重读；失败过则重试）。读取的发起权放在这里而不是组件里，是这条不变量：
   * **请求由「打开哪篇文档」决定，与组件是否挂载无关**——组件渲染/卸载/重挂不发请求，
   * 于是也不存在「切项目时用旧路径去新项目读同一篇」的窗口。
   *
   * `options.dedupeInFlight`：同一篇**正在飞**时是否复用那条请求。只有「一次挂载里会调
   * 两次」的调用方（深链接 effect，StrictMode 下双调用）需要它——那是旧版一次打开只发一条
   * GET 的等价物。用户动作（点树、点首页卡、前进后退）**不带**这个开关：旧版每次
   * `loadNote` 都会重新 fetch，因此挂住的请求（没有超时）不该让作者在这篇文档上卡死。
   */
  requestOpen: (
    projectId: string,
    path: string,
    options?: { dedupeInFlight?: boolean },
  ) => void;
  /**
   * **带已知正文打开**（新建 / 从模板新建的落点）。
   *
   * 与 `requestOpen` 的唯一区别：正文已经在手上（mutation 的返回值），因此**不发起读取**
   * —— 这正是「新建笔记的请求序列是 `POST` → `GET` 各一次」能成立的原因（多一条 GET 就是
   * oracle 的 onlyInNext）。已有正文的条目不会被覆盖（与 `requestOpen` 同一条草稿优先规则）。
   */
  openWithContent: (
    projectId: string,
    path: string,
    content: string,
    revisionId?: string | null,
  ) => void;
  edit: (content: string) => void;
  /** 捕获当前草稿并返回 CAS 凭据；调用方拿它去 `documentService.save`。无文档时返回 null。 */
  beginSave: () => { request: EditorDocumentRequest } | null;
  /** 捕获**指定条目**的草稿并返回 CAS 凭据（自动保存的回落路径用）。 */
  beginSaveFor: (key: string) => { request: EditorDocumentRequest } | null;
  /**
   * 改名/移动之后**就地改写会话的键**：`mapper` 把每个条目的路径映射成新路径（返回原值
   * 表示不受影响）。由调用方传入（`graph.ts` 的 `rewriteNotePath` / `rewriteFolderPath`）——
   * 路径改写的**规则只有一份**，store 不复制它。草稿、脏标记、`savedContent` 全部原样保留。
   */
  rekeyPaths: (mapper: (path: string) => string) => void;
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
  /**
   * 发起一次保存（**手动与自动保存共用的唯一路径**）。
   *
   * 载荷取自 `beginSave()` 捕获的那份草稿；结果按请求归属落地（`completeSave` 的 CAS、
   * `failSave` 的 documentRefId 判定）。没有当前文档时是 no-op。
   */
  saveNow: () => void;
  /**
   * 保存**指定**条目（自动保存在「活动条目还没有正文」时回落到上一篇用，见 `scheduleAutosave`）。
   * 键不存在或没有正文时是 no-op。
   */
  saveNowFor: (key: string) => void;
  /**
   * 武装一次防抖自动保存（旧版 `autoSave()`，`app.js:11479-11517`）：总是先清掉上一个
   * 定时器再重新武装。**排程不查脏、触发也不查脏**，触发时保存**当时活动的那篇**。
   */
  scheduleAutosave: () => void;
  /**
   * 登记保存实现（组件的 `save` 注入点）。传 `undefined` 表示用默认的 services 调用。
   *
   * 存在的理由：自动保存由 store 的定时器发起，必须和手动保存走**同一条**路径——
   * 否则两条路会各自漂移（这正是二审点名的形态）。
   */
  setDocumentSaver: (saver: DocumentSaver | undefined) => void;
  /** 只清当前文档，**不删 Map 里的状态**（切回来仍是同一份草稿）。 */
  close: () => void;
  getActive: () => ActiveDocument | null;
  /**
   * 仅测试用：清空全部会话状态、飞行中的读取、挂起的自动保存定时器与保存实现。
   */
  resetForTests: () => void;
};

/** 保存的目标身份。**必须随载荷一起传**（见下面 `DocumentSaver` 的说明）。 */
export type DocumentSaveTarget = { projectId: string; path: string };

/**
 * 保存实现：**目标身份 + 正文**。
 *
 * 为什么强制带上身份（而不是只吃正文）：注入点若只拿得到正文，自动保存的**回落**
 * （保存的不是当前文档）就会把候选的正文打到**活动文档**的路径上——一次静默错写。
 * 身份随载荷走之后，注入点与默认实现都只能写到「这份草稿真正属于的那篇文档」。
 */
export type DocumentSaver = (
  target: DocumentSaveTarget,
  content: string,
) => Promise<{ revisionId?: string | null }>;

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

/**
 * 每次调用现建一个 api-client，而不是模块级单例。
 *
 * 理由是可测性：`createApiClient()` 在构造时就把 `fetch` 绑定了（`defaultFetch()`），
 * 模块级单例会在**导入时**绑定真实 fetch，于是测试里 `vi.stubGlobal("fetch", …)`
 * 影响不到它——「配置只取一次」那条断言就只能靠传自定义 `load` 绕过闸门（等于没测）。
 * 现建实例后，`fetch` 在**调用时**解析，那条断言才真的走在生产代码的门控上。
 */
function loadBackendConfig(): Promise<{ autosaveDelayMs?: unknown }> {
  return createApiClient().json<{ autosaveDelayMs?: unknown }>("/api/config");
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

/** 组件登记的保存实现（`undefined` = 用默认的 services 调用）。 */
let documentSaver: DocumentSaver | null = null;

/** 默认保存：`POST /api/notes/{path}`（last-write-wins，后端不返回 409）。 */
async function defaultSave(target: DocumentSaveTarget, content: string): Promise<{ revisionId?: string | null }> {
  const payload = (await documentService.save(target.projectId, target.path, content)) as
    | { revisionId?: string | null }
    | null
    | undefined;
  return { revisionId: payload?.revisionId ?? null };
}

/**
 * 自动保存的定时器。**整个应用只有一个**（旧版 `saveTimeout` 的单变量形状，`app.js:11481`）。
 *
 * 放在模块级而不是组件 ref 里，是被实测出来的：组件级定时器在「卸载不清（要保旧版语义）」
 * 与「清了会吃掉最后 1 秒改动」之间没有出路——卸载后重挂会让新旧两个定时器并存，
 * 同一份内容打两次 POST（旧版只有一次）。放进 store 之后只有一个定时器，
 * 卸载/重挂/切文档都不影响它，也不需要任何清理。
 */
let autosaveTimer: number | null = null;

/** 清掉挂起的自动保存（仅测试与 `resetForTests` 用；生产路径只有重新武装时才清）。 */
export function cancelAutosaveForTests(): void {
  if (autosaveTimer !== null) {
    window.clearTimeout(autosaveTimer);
    autosaveTimer = null;
  }
}

/** 正在飞的读取（只用于去重；落地即删）。 */
const inflightReads = new Map<string, Promise<DocumentReadResult>>();

/**
 * 每个 key 的**最新读取序号**。
 *
 * 存在的理由：重试会让同一篇文档先后有两条在飞的读取（旧的那条可能挂住或迟到），
 * 只有最新那条有权落地。没有这道闸门，「旧的慢响应后到」会把作者刚读到的内容换成更旧的一份。
 */
const latestReadGeneration = new Map<string, number>();
let readGeneration = 0;

function startRead(key: string, projectId: string, path: string): void {
  const generation = ++readGeneration;
  latestReadGeneration.set(key, generation);
  const promise = readDocument(projectId, path);
  inflightReads.set(key, promise);
  const settle = () => {
    if (inflightReads.get(key) === promise) inflightReads.delete(key);
  };
  // 两条分支都要接：只接成功分支会让失败在控制台里变成 unhandled rejection。
  void promise.then(settle, settle);
  promise.then(
    (result) => {
      if (latestReadGeneration.get(key) !== generation) return; // 已被更新的一次读取取代
      applyReadResult(key, projectId, path, result);
    },
    (error) => {
      if (latestReadGeneration.get(key) !== generation) return;
      applyOpenFailure(key, projectId, path, error);
    },
  );
}

/**
 * 清空读取相关的模块级状态（`resetForTests` 用）。
 *
 * 它们是模块级的（不在 state 里），`set` 清不掉：漏了的话，上一条用例留下的未落地
 * promise 会被下一条用例的同一篇文档复用，于是「这次打开读了什么」变成随机事实。
 */
function clearReadState(): void {
  inflightReads.clear();
  latestReadGeneration.clear();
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
  if (!entries) return;
  // 旧版在这里（`await response.json()` 之后）赋值 `currentNote`。**但只在这篇还是当前文档时**：
  // `close()`（项目切换/删除）已经把候选清空了，一个迟到的响应不该把它重新填回来——
  // 否则那条陈旧的定时器会去写一篇已经关掉的文档（旧版这里 `currentNote` 是 ''）。
  const stillActive = state.activeKey === key;
  useDocumentSessionStore.setState(
    stillActive ? { entries, lastActiveWithDocument: key } : { entries },
  );
}

/** 读取失败落地：同样不切当前文档（失败的读取不得把别处的文档变成错误态）。 */
function applyOpenFailure(key: string, projectId: string, path: string, error: unknown): void {
  const state = useDocumentSessionStore.getState();
  const entry = state.entries.get(key) ?? blankEntry(projectId, path);
  if (entry.document) return;
  // **404 是「这篇不存在」**：旧版在 `app.js:10610` 把 `currentNote` 置空（静默回首页），
  // 于是那条陈旧的 `saveTimeout` 触发时 `saveNote()` 因没有当前笔记而早退。新版镜像它——
  // 否则「A 脏 → 点开一篇 404 的笔记 → 1 秒后」会 POST 一次 A，而旧版不会。
  // **只有 404 清**：500/断网只是「这次没读到」，当前文档仍然是它（错误也保持可见）。
  const notFound = error instanceof ApiError && error.status === 404;
  const clearActive = notFound && state.activeKey === key;
  useDocumentSessionStore.setState({
    entries: withEntry(state.entries, key, {
      ...entry,
      openError: error ?? new Error("打开文档失败"),
      saveStatus: null,
    }),
    // 清掉「当前文档」与回落候选（旧版两处都是 `currentNote = ''`）。
    ...(clearActive ? { activeKey: "", lastActiveWithDocument: "" } : null),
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
  lastActiveWithDocument: "",
  pending: null,

  requestOpen: (projectId, path, options = {}) => {
    if (!projectId || !path) return;
    const key = documentKey(projectId, path);
    const current = get();
    const entry = current.entries.get(key);
    if (entry?.document) {
      // 已有正文：只切当前文档，**不重读**（草稿优先——重读的结果要么被丢弃，要么覆盖草稿）。
      // 旧版每次点击都会重读，这条差异已登记在报告里。
      set({
        activeKey: key,
        lastActiveWithDocument: key,
        pending: current.activeKey === key ? current.pending : null,
      });
      return;
    }
    set({
      entries: withEntry(current.entries, key, entry ?? blankEntry(projectId, path)),
      activeKey: key,
      pending: current.activeKey === key ? current.pending : null,
    });
    // 读取在此发起：它属于**这篇文档**（key），与任何组件的挂载/卸载无关。
    //
    // 只有显式要求去重的调用方（深链接 effect，StrictMode 下会调两次）才复用正在飞的那条。
    // **其余一律重发**：用户再点一次、切走再切回、前进后退，都是旧版 `loadNote` 会重新
    // fetch 的场景；不重试会让这篇文档在**整个会话里**只能靠刷新页面恢复（挂住的请求没有
    // 超时，也只有重发才救得回来）。重试期间旧错误保持可见，直到新响应落地。
    if (options.dedupeInFlight && inflightReads.has(key) && !entry?.openError) return;
    startRead(key, projectId, path);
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
    const active = activeEntry(get());
    if (!active) return null;
    return get().beginSaveFor(active.key);
  },

  beginSaveFor: (key) => {
    const current = get();
    const entry = current.entries.get(key);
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
    // 与 `failSave` 对称：按 `request.documentRefId` 找到**拥有者条目**，而不是只看当前文档。
    // 只看当前文档的后果是「切走之后完成的那次保存」被整条丢弃 ⇒ 拥有者条目永远停在
    // `saving: true`（今天无害，但理由与 failSave 那处一字不差）。
    const key = request?.documentRefId;
    const entry = key ? current.entries.get(key) : null;
    if (!entry?.document) return;
    const document = completeEditorDocumentSave(
      entry.document,
      request,
      result?.revisionId ?? null,
    );
    // CAS 早退：reducer 原样返回入参 ⇒ 这份响应不属于这份草稿（迟到、或版本对不上）。
    // **一个字都不改**，包括状态：把 pending 清掉会把「保存中」变成「已保存」。
    if (document === entry.document) return;
    const settled =
      current.pending?.key === key && current.pending.request === request ? null : current.pending;
    set({
      entries: withEntry(current.entries, key, { ...entry, document, saveStatus: null }),
      pending: settled,
    });
  },

  saveNow: () => {
    const active = selectActive(get());
    if (!active) return;
    get().saveNowFor(active.key);
  },

  openWithContent: (
    projectId: string,
    path: string,
    content: string,
    revisionId: string | null = null,
  ) => {
    if (!projectId || !path) return;
    const key = documentKey(projectId, path);
    const current = get();
    const entries = entriesWithDocument(current, projectId, path, content, revisionId ?? null);
    if (!entries) {
      // 已有正文：只切当前文档，**绝不覆盖**（与 `requestOpen` 的规则一致）。
      set({
        activeKey: key,
        lastActiveWithDocument: key,
        pending: current.activeKey === key ? current.pending : null,
      });
      return;
    }
    set({ entries, activeKey: key, lastActiveWithDocument: key, pending: null });
  },

  rekeyPaths: (mapper) => {
    const current = get();
    let entries = current.entries;
    let activeKey = current.activeKey;
    let lastActiveWithDocument = current.lastActiveWithDocument;
    let changed = false;
    /** 改键后仍**没有正文**的条目：需要重新武装一次读取（见下面的循环）。 */
    const needsRead: Array<{ key: string; projectId: string; path: string }> = [];
    for (const entry of current.entries.values()) {
      const nextPath = mapper(entry.path);
      if (nextPath === entry.path) continue;
      const nextKey = documentKey(entry.projectId, nextPath);
      // **目标键已被另一条条目占用时跳过**（不覆盖）：`Map.set` 会静默吃掉那一条，
      // 后果是**另一篇文档的内存草稿无声消失**。可达路径很窄（把笔记拖进一个已有同名
      // 笔记的目录；服务端也会覆盖那个文件），但代价是别人的未保存内容——
      // 宁可让撞名的这一条保持旧键（作者还能看到它、还能保存），也不吃掉它。
      if (nextKey !== entry.key && entries.has(nextKey)) continue;
      const next = new Map(entries);
      next.delete(entry.key);
      next.set(nextKey, {
        ...entry,
        key: nextKey,
        path: nextPath,
        // 正文状态机里的 `documentRefId` 就是条目键（CAS 的凭据）：不改它，之后所有
        // `beginSave` 拿到的凭据都指向旧键，`completeSave`/`failSave` 的归属判定会找不到条目。
        document: entry.document
          ? { ...entry.document, documentRefId: nextKey, chapterId: nextPath }
          : entry.document,
      });
      entries = next;
      changed = true;
      if (activeKey === entry.key) activeKey = nextKey;
      if (lastActiveWithDocument === entry.key) lastActiveWithDocument = nextKey;
      // 这一条改键后**没有正文**（首读还在飞，或者还没读过）→ 重新武装一次。
      // 不重新武装的后果：`applyReadResult` 按**旧键**找条目、找不到就返回，条目永远停在
      // `loading`，作者看到的是一个一直转圈的编辑面，直到他再点一次那篇文档才自愈。
      if (!entry.document) needsRead.push({ key: nextKey, projectId: entry.projectId, path: nextPath });
    }
    if (!changed) return;
    // 在飞的那次保存打的是**旧路径**（文件已经改名/移动，那条请求会 404）：丢掉挂起态，
    // 草稿照旧留在条目上（`dirty` 仍为 true），作者下一次保存会打到新路径。
    set({ entries, activeKey, lastActiveWithDocument, pending: null });
    // 在**落地之后**再武装：`startRead` 的回调会读 store 的状态，先落地才不会读到旧 entries。
    for (const target of needsRead) startRead(target.key, target.projectId, target.path);
  },

  saveNowFor: (key) => {
    const started = get().beginSaveFor(key);
    if (!started) return;
    const { request } = started;
    const entry = useDocumentSessionStore.getState().entries.get(key);
    if (!entry?.document) return;
    const target: DocumentSaveTarget = { projectId: entry.projectId, path: entry.path };
    const saver = documentSaver ?? defaultSave;
    saver(target, String(request.snapshot.body ?? "")).then(
      (result) => get().completeSave(request, result),
      (error: unknown) => {
        // 服务端明确拒绝（4xx/5xx）→ 保存失败；请求根本没走通（断网、超时）→ **结果未知**，
        // 不能宣称失败（服务端可能已经落盘），也不能宣称成功。这就是 unknown 那一档的来处。
        get().failSave(request, error, error instanceof ApiError ? "error" : "unknown");
      },
    );
  },

  scheduleAutosave: () => {
    // 旧版 `autoSave()` 的第一句：`if (this.saveTimeout) clearTimeout(this.saveTimeout)`
    // （`app.js:11481-11483`）。**排程不查脏**——旧版每次 `@input` 都无条件武装。
    if (autosaveTimer !== null) {
      window.clearTimeout(autosaveTimer);
      autosaveTimer = null;
    }
    autosaveTimer = window.setTimeout(() => {
      autosaveTimer = null;
      // 触发时保存**当时活动的那篇**（旧版那条陈旧的 `saveTimeout` 回调里调的也是
      // `this.saveNote()`，它保存 `this.currentNote`）。**触发也不查脏**：旧版排的就是一次
      // `saveNote`，因此「打字 → 立刻 Ctrl+S」在两侧都是两次 POST（手动在先、约 1 秒后防抖一次）。
      const state = useDocumentSessionStore.getState();
      if (selectActive(state)?.document) {
        state.saveNow();
        return;
      }
      // 当前活动条目**还没有正文**（正在读 / 读取失败）：回落到「最后一个有正文的、
      // 成为过活动文档的那一篇」——旧版在这个窗口里 POST 的就是它（`loadNote` 在
      // `await response.json()` 之后才改 `currentNote`，`app.js:10621`）。
      // **不查脏**：与主路径、与旧版 `saveNote()` 一致（`app.js:11878-11883` 没有脏检查，
      // 因此「编辑 A → Ctrl+S 清脏 → 打开 C 且 C 挂住」在两侧都是会多发一次 A 的 POST）。
      const fallback = state.entries.get(state.lastActiveWithDocument);
      if (!fallback?.document) return; // 没有任何有正文的文档 ⇒ no-op
      state.saveNowFor(fallback.key);
    }, getAutosaveDelayMs());
  },

  setDocumentSaver: (saver) => {
    documentSaver = saver ?? null;
  },

  failSave: (request, error, status = "error") => {
    const current = get();
    // 请求归属：失败记到**这次保存所属的那篇文档**上，而不是「当前活动文档」。
    // 记到当前文档头上就是那条跨文档渗漏（B 显示红色告警、挂起态被清掉）；
    // 而整条丢弃又会让源条目永远停在 `saving: true` 且从不带 `saveError`
    // （切回去看到的是一份卡住的文档）。按 documentRefId 找到拥有者是最小的正确解。
    const key = request?.documentRefId;
    const entry = key ? current.entries.get(key) : null;
    if (!entry?.document) return; // 这篇文档已经不在会话里（关闭/从未打开）⇒ 无可记
    const document = failEditorDocumentSave(entry.document, error);
    set({
      entries: withEntry(current.entries, key, { ...entry, document, saveStatus: status }),
      pending: current.pending?.key === key && current.pending.request === request ? null : current.pending,
    });
  },

  close: () =>
    set({
      activeKey: "",
      // 旧版 `clearCurrentDocumentForStoryProject` 把 `currentNote` 清空（`app.js:1681`），
      // 于是那条陈旧的 `saveTimeout` 触发时 `saveNote()` 直接早退（没有 currentNote）——
      // 这里的回落候选必须一起清掉，否则会多发一条旧版不会发的 POST。
      lastActiveWithDocument: "",
      pending: null,
    }),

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
    // 读取状态、自动保存定时器、保存实现都是**模块级**的（不在 state 里），`set` 清不掉：
    // 漏掉任何一项，都会让下一条用例观察到上一条用例留下的东西。
    clearReadState();
    cancelAutosaveForTests();
    documentSaver = null;
    set({
      entries: new Map<string, DocumentEntry>(),
      activeKey: "",
      lastActiveWithDocument: "",
      pending: null,
    });
  },
}));
