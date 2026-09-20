import { useEffect } from "react";
import { StatusPill } from "@app/components/StatusPill";
import { t } from "@app/i18n";
import { ApiError } from "@app/services/api-client";
import {
  documentKey,
  noteUrl,
  selectActive,
  selectActiveStatus,
  useDocumentSessionStore,
  type DocumentStatus,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { documentService } from "../hooks";
import { serverMessage } from "../errors";

/**
 * 文档编辑面（**占位实现**：一个受控 textarea）。
 *
 * ⚠️ 这不是编辑器。**CodeMirror 6 是计划 6 的交付物**，编辑器的全部行为差异清单
 * （Tab/Enter 缩进、Markdown 续行、输入法合成、语法蒙层、滚动同步、撤销栈……）
 * 也在那份计划里产出。本切片只保证**会话状态机成立**：草稿、脏标记、保存、
 * 迟到响应被丢弃、正文不进 query cache。因此这里的 textarea 只做三件事：
 * 显示会话草稿、把输入写回会话、按 Ctrl/Cmd+S 走一次保存。
 *
 * 三条硬规则落到本文件：
 *
 * 1. **正文不进 query cache。** 打开时调一次 `documentService.read`
 *    （本组件不 import react-query），读完立刻交给会话 store；此后没有任何路径会
 *    因为「revision 变了」「保存成功了」而重新读取。设计 §8.2 记录的丢字 bug
 *    （保存 → revision 变化 → 重新拉取 → 覆盖缓冲区）就死在这一条上。
 * 2. **迟到的响应一律丢弃。** 读取用 effect 的 `cancelled` 生成令牌；保存用 reducer
 *    的 CAS（`documentRefId` + `editVersion`），本组件不实现自己的判定。
 * 3. **失败必须有文本。** 打开失败与保存失败都渲染 `role="alert"` 且带原因文案。
 */

/** 同一 (projectId, path) 的读取去重（只在飞行期间）。 */
const inflightReads = new Map<string, Promise<{ content: string }>>();

/**
 * 读取去重存在的**唯一**理由：`app.html` 的挂载点是 StrictMode，挂载副作用会跑两遍，
 * 而旧版一次打开只发一条 `GET /api/notes/<path>`。不去重就会在对照里把一条真实差异
 * （新版多发一次请求）掩埋成「StrictMode 折叠规则吃掉的」。响应落地即从表里删除，
 * 因此后来的打开（A → B → A）仍然各发一条，与旧版一致。
 */
function readOnce(
  projectId: string,
  path: string,
  read: (projectId: string, path: string) => Promise<{ content: string }>,
): Promise<{ content: string }> {
  const key = documentKey(projectId, path);
  const existing = inflightReads.get(key);
  if (existing) return existing;
  const promise = read(projectId, path);
  inflightReads.set(key, promise);
  const settle = () => {
    if (inflightReads.get(key) === promise) inflightReads.delete(key);
  };
  // 两条分支都要接：只接成功分支会让失败在控制台里变成 unhandled rejection。
  void promise.then(settle, settle);
  return promise;
}

/**
 * 仅供测试：清掉飞行中的读取表。
 *
 * 它是**模块级**状态（与 store 无关），因此 `resetForTests()` 清不掉它；上一条用例留下的
 * 未落地 promise 会被下一条用例的同一篇文档复用，于是「读了什么」变成随机事实。
 * 这是本项目已有的形态（`useFolderTree` 的 `resetFolderTreeCacheForTests` 同理）。
 */
export function resetDocumentReadsForTests(): void {
  inflightReads.clear();
}

/**
 * 会话状态 → 显示文案与 tone。
 *
 * 「就绪」与「已保存」同为绿色：两种情况下缓冲区都**与服务端一致**，区别只在按钮上
 * （刚打开时按钮是禁用的「保存」）。这一档不是可有可无的——它就绪时显示，作者一眼能看出
 * 「当前没有未保存的修改」。
 */
const STATUS_TONE: Record<DocumentStatus, "green" | "accent" | "red" | "neutral"> = {
  loading: "neutral",
  ready: "green",
  saved: "green",
  unsaved: "accent",
  saving: "accent",
  error: "red",
  unknown: "red",
};

const STATUS_LABEL_KEY: Record<DocumentStatus, string> = {
  loading: "common.loading",
  ready: "common.saved",
  saved: "common.saved",
  unsaved: "settings.unsaved_changes",
  saving: "common.saving",
  error: "common.error",
  unknown: "common.error",
};

/** 保存按钮的文案（任务书指定：common.save / common.saving / common.saved）。 */
const SAVE_LABEL_KEY: Record<DocumentStatus, string> = {
  loading: "common.loading",
  ready: "common.save",
  unsaved: "common.save",
  saving: "common.saving",
  saved: "common.saved",
  // 失败态按钮回到「保存」：失败后要能重试，按钮不能被换成一个不可点的状态。
  error: "common.save",
  unknown: "common.save",
};

/** 默认读取：**模块级稳定引用**（放组件里会让 effect 每次渲染都重跑）。 */
function defaultRead(projectId: string, path: string): Promise<{ content: string }> {
  return documentService.read(projectId, path);
}

type DocumentSurfaceProps = {
  projectId: string;
  path: string;
  /**
   * 保存的注入点（测试用）。默认走 `documentService.save(projectId, path, content)`——
   * 组件里不写死 fetch，也不写死路径。
   */
  save?: (content: string) => Promise<{ revisionId?: string | null }>;
  /**
   * 读取的注入点（测试用），与 `save` 对称。默认走 `documentService.read`。
   * 抽出来才能把两条最要紧的规则**测出来**：「打开时只读一次」「保存后不重读」。
   */
  read?: (projectId: string, path: string) => Promise<{ content: string }>;
};

export default function DocumentSurface({ projectId, path, save, read }: DocumentSurfaceProps) {
  const entry = useDocumentSessionStore(selectActive);
  const status = useDocumentSessionStore(selectActiveStatus);
  const expandFolderForNote = useUiStore((state) => state.expandFolderForNote);

  const readDocument = read ?? defaultRead;

  /**
   * 打开：读一次 → 交给会话 store。
   *
   * `readDocument` 刻意**不进依赖数组**：它是注入点，不是数据输入。放进去会让「调用方传了
   * 内联函数」变成每渲染一次读一次的循环，而这里要的语义是「路径变了、或文档变了才重新打开」。
   */
  useEffect(() => {
    if (!projectId || !path) return;
    // 旧版 loadNote 的树侧动作（`app.js:10603`）：打开后展开该文档所在的各级目录，
    // 否则从树里打开深层文档时，作者看不到自己点的是哪一条。
    expandFolderForNote(path);
    // 历史：只在当前 URL 与这篇文档不一致时写。由 URL 进来的打开（刷新、前进后退）
    // 天然一致，因此不会多写一条历史——旧版同样是 `loadNote(path, false)`（不写历史）。
    const url = noteUrl(path);
    if (window.location.pathname !== url) {
      const state = { notePath: path, searchQuery: "", homepageFolder: useUiStore.getState().selectedHomepageFolder };
      // 旧版 `loadItemFromURL` 对「URL 里带 .md」的形态用 replaceState 清理，
      // 应用内打开（loadNote 的 updateHistory=true）才 pushState。
      if (/\.md$/i.test(window.location.pathname)) window.history.replaceState(state, "", url);
      else window.history.pushState(state, "", url);
    }

    let cancelled = false;
    readOnce(projectId, path, readDocument).then(
      (document) => {
        // 生成令牌（硬纪律 3）：路径变了或组件卸载了，这份响应就不属于当前文档。
        if (cancelled) return;
        useDocumentSessionStore.getState().open(projectId, path, document.content);
      },
      (error) => {
        if (cancelled) return;
        // 已有正文的文档不会被这一条拖成错误态（见 store 的 failOpen）。
        useDocumentSessionStore.getState().failOpen(projectId, path, error);
      },
    );
    return () => {
      cancelled = true;
    };
    // 依赖只跟「打开哪篇文档」有关（`readDocument` 见上）。
  }, [projectId, path, expandFolderForNote]);

  const document = entry?.document ?? null;
  const draft = document ? String(document.snapshot.body ?? "") : "";
  const error = entry?.openError ?? document?.saveError ?? null;
  const errorText = error ? serverMessage(error) || t("common.error") : "";

  /** 保存：载荷取自**会话里捕获的那份草稿**，不是渲染时再读一次 DOM。 */
  const runSave = () => {
    const session = useDocumentSessionStore.getState();
    const started = session.beginSave();
    if (!started) return;
    const { request } = started;
    const doSave = save ?? (async (content: string) => {
      const payload = (await documentService.save(projectId, path, content)) as
        | { revisionId?: string | null }
        | null
        | undefined;
      return { revisionId: payload?.revisionId ?? null };
    });
    // 载荷 = **这次保存捕获的那份草稿**（`beginSave` 的返回值），不是渲染时再读一次 DOM。
    doSave(String(request.snapshot.body ?? "")).then(
      (result) => useDocumentSessionStore.getState().completeSave(request, result),
      (saveError: unknown) => {
        // 服务端明确拒绝（4xx/5xx）→ 保存失败；请求根本没走通（断网、超时）→ **结果未知**，
        // 不能宣称失败（服务端可能已经落盘），也不能宣称成功。这就是 unknown 那一档的来处。
        const status = saveError instanceof ApiError ? "error" : "unknown";
        useDocumentSessionStore.getState().failSave(saveError, status);
      },
    );
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // 旧版 `app.js:1147`：(ctrlKey || metaKey) && key.toLowerCase() === 's'，
    // **不要求** !shiftKey——Ctrl/Cmd+Shift+S 在旧版同样保存。
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s") return;
    event.preventDefault();
    // 阻止冒泡：Task 9 的全局快捷键里也有一条 Ctrl/Cmd+S（`use-global-shortcuts`），
    // 不拦住会让「焦点在正文里按一次 Ctrl+S」变成两次 POST。
    event.stopPropagation();
    runSave();
  };

  if (!projectId || !path) return null;

  // 打开中：**不渲染可编辑的正文**。给出一个空白的编辑器会让作者以为文档是空的、
  // 或者在正文到达前打的字被随后的 open 丢弃。
  if (status === "loading") {
    return (
      <div role="status" className="rounded-card border border-line bg-page p-6 text-sm text-ink-3">
        {t("common.loading")}
      </div>
    );
  }

  const dirty = document?.dirty === true;

  return (
    <div className="flex h-full flex-col gap-2" data-note-path={path}>
      <div className="flex items-center justify-between gap-2">
        <StatusPill tone={STATUS_TONE[status]}>{t(STATUS_LABEL_KEY[status])}</StatusPill>
        <button
          type="button"
          disabled={!dirty}
          onClick={runSave}
          className="rounded-control bg-accent px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
        >
          {t(SAVE_LABEL_KEY[status])}
        </button>
      </div>

      {/* 失败必须有可读文本（打开失败与保存失败都走这里）。 */}
      {errorText ? (
        <div role="alert" className="rounded-chip border border-error px-2 py-1 text-xs text-error">
          {errorText}
        </div>
      ) : null}

      {document ? (
        <textarea
          value={draft}
          onChange={(event) => useDocumentSessionStore.getState().edit(event.target.value)}
          onKeyDown={onKeyDown}
          // 旧版正文的 placeholder 与可访问名（`index.html:9813-9814`）——
          // 不是 `notes.input_placeholder`，那是命名框（「文档名称」）的 key。
          placeholder={t("editor.placeholder")}
          aria-label={t("editor.note_editor")}
          className="min-h-0 flex-1 resize-none rounded-card border border-line bg-page p-3 text-sm leading-6 text-ink"
        />
      ) : null}
    </div>
  );
}
