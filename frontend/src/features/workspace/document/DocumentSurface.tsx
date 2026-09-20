import { useEffect, useRef } from "react";
import { StatusPill } from "@app/components/StatusPill";
import { t } from "@app/i18n";
import { ApiError } from "@app/services/api-client";
import {
  documentKey,
  getAutosaveDelayMs,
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
 * **本组件不读正文**：读取由会话 store 在 `requestOpen` 时发起（按文档身份，见
 * `state/document-session.ts`）。因此组件的渲染/卸载/重挂都不会产生任何请求——
 * 这条正是「切项目时用旧路径去新项目读同一篇」「同一篇文档重挂发第二次 GET」
 * 两个缺陷的结构性解法。本文件只剩三件事：显示、写回、保存。
 *
 * 三条硬规则落到本文件：
 *
 * 1. **正文不进 query cache。** 本组件不 import react-query；打开路径上没有任何
 *    「因为 revision 变了/保存成功了而重读」的分支。设计 §8.2 记录的丢字 bug
 *    （保存 → revision 变化 → 重新拉取 → 覆盖缓冲区）就死在这一条上。
 * 2. **迟到的响应不覆盖草稿。** 保存用 reducer 的 CAS（`documentRefId` + `editVersion`），
 *    本组件不实现自己的判定；保存的**载荷**取自 `beginSave()` 捕获的那份请求
 *    （见 `runSave`），而不是渲染时再读一次 DOM 或 state——这才是「不会把半截输入
 *    当成整篇写出去」的机制。
 * 3. **失败必须有文本。** 打开失败与保存失败都渲染 `role="alert"` 且带原因文案。
 */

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

/**
 * pill 的文案。**刻意粗粒度**：`unknown` 与 `error` 共用 `common.error`——它显示的是
 * 「这次保存没成功」，更细的分档（「结果未知，可能已落盘」）需要词表新增条目，
 * 而语言包不是本切片的范围。两档的区别体现在**语义**上（unknown 不得被当成「一定没保存」
 * 去重试，见 `runSave` 与 store 的 `saveStatus`），不体现在这行字上。
 */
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

type DocumentSurfaceProps = {
  projectId: string;
  path: string;
  /**
   * 保存的注入点（测试用）。默认走 `documentService.save(projectId, path, content)`——
   * 组件里不写死 fetch，也不写死路径。
   */
  save?: (content: string) => Promise<{ revisionId?: string | null }>;
};

export default function DocumentSurface({ projectId, path, save }: DocumentSurfaceProps) {
  const entry = useDocumentSessionStore(selectActive);
  const status = useDocumentSessionStore(selectActiveStatus);
  const expandFolderForNote = useUiStore((state) => state.expandFolderForNote);

  /**
   * 打开一篇文档时的**纯副作用**：展开祖先目录 + 写历史。
   *
   * **这里没有读取**：正文由 `requestOpen` 按文档身份读一次（`state/document-session.ts`），
   * 组件只负责它自己该负责的两件事。因此本 effect 重跑（卸载重挂、StrictMode 双调用）
   * 不会产生任何请求。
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
  }, [projectId, path, expandFolderForNote]);

  const document = entry?.document ?? null;
  const draft = document ? String(document.snapshot.body ?? "") : "";
  const error = entry?.openError ?? document?.saveError ?? null;
  const errorText = error ? serverMessage(error) || t("common.error") : "";

  /**
   * 保存。载荷取自 `beginSave()` 返回的 request（**那次保存捕获的草稿快照**），
   * 而不是渲染时再读一次 DOM/state——两次保存请求各自携带自己那一刻的草稿，
   * 迟到的响应也就无法冒充当前草稿（CAS 用 `editVersion` 把它挡在外面）。
   */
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
    doSave(String(request.snapshot.body ?? "")).then(
      (result) => useDocumentSessionStore.getState().completeSave(request, result),
      (saveError: unknown) => {
        // 服务端明确拒绝（4xx/5xx）→ 保存失败；请求根本没走通（断网、超时）→ **结果未知**，
        // 不能宣称失败（服务端可能已经落盘），也不能宣称成功。这就是 unknown 那一档的来处。
        const status = saveError instanceof ApiError ? "error" : "unknown";
        // 带上 request：失败只记在**这次保存所属的文档**上，切走之后落地的失败不会
        // 记到当前这篇头上（见 store 的 failSave）。
        useDocumentSessionStore.getState().failSave(request, saveError, status);
      },
    );
  };

  const autosaveTimer = useRef<number | null>(null);
  const autosaveKeyRef = useRef(documentKey(projectId, path));

  const cancelAutosave = () => {
    if (autosaveTimer.current !== null) {
      window.clearTimeout(autosaveTimer.current);
      autosaveTimer.current = null;
    }
  };

  /**
   * 排程一次防抖自动保存（旧版 `autoSave()`，`app.js:11479-11517`：`clearTimeout` 掉上一次，
   * 再 `setTimeout(saveNote, autosaveDelayMs)`；延时默认 1000ms，由 `/api/config` 覆盖）。
   *
   * 三条刻意照抄旧版的细节：
   * - **触发时不再看脏**：排的就是一次 `saveNote`。因此「打字 → 立刻 Ctrl+S」会打出**两次**
   *   POST（手动在先、约 1 秒后防抖一次），两侧一致（`app.js:1147` 的 Ctrl+S 也不清定时器）。
   * - **定时器属于文档，不属于组件**：回调先核对「排程时那篇文档还是当前文档」，切走了就不写
   *   （旧版 `saveNote` 保存的也是 `this.currentNote`）。
   * - **卸载不清定时器**（只在文档切换时清，见下面的 effect）：旧版编辑器是 `x-show`、
   *   不卸载，而这个切片是条件渲染——若卸载时清掉，作者刚打完字就点「新建项目」查看表单
   *   再取消，最后 1 秒的改动就不会自动落盘了。
   */
  const scheduleAutosave = () => {
    cancelAutosave();
    const scheduledKey = documentKey(projectId, path);
    autosaveTimer.current = window.setTimeout(() => {
      autosaveTimer.current = null;
      const session = useDocumentSessionStore.getState();
      if (session.activeKey !== scheduledKey) return;
      runSave();
    }, getAutosaveDelayMs());
  };

  /**
   * 切换文档时清掉挂起的自动保存（旧版切文档会走 `loadNote`，那条路径上原先排的
   * `saveTimeout` 仍在——本切片按评审要求显式清掉，避免它落到另一篇文档上）。
   */
  useEffect(() => {
    const renderedKey = documentKey(projectId, path);
    if (autosaveKeyRef.current === renderedKey) return; // 首次渲染：ref 就是当前 key，不清
    autosaveKeyRef.current = renderedKey;
    cancelAutosave();
    // `cancelAutosave` 只是 ref 的读写，不参与依赖判定。
  }, [projectId, path]);

  const onChange = (event: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = event.target.value;
    useDocumentSessionStore.getState().edit(value);
    // 旧版 `index.html:9795` 的 `@input="autoSave(); …"`。**只在真的变脏时**排程：
    // 内容与已保存版本一致就没有要写的东西（旧版不做这个判断，多打一次恒等的 POST；
    // 这是有意收紧的一处，见报告）。
    if (useDocumentSessionStore.getState().getActive()?.dirty === true) scheduleAutosave();
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // 旧版 `app.js:1147`：(ctrlKey || metaKey) && key.toLowerCase() === 's'，
    // **不要求** !shiftKey——Ctrl/Cmd+Shift+S 在旧版同样保存。
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s") return;
    event.preventDefault();
    // 阻止冒泡：Task 9 的全局快捷键里也有一条 Ctrl/Cmd+S（`use-global-shortcuts`），
    // 不拦住会让「焦点在正文里按一次 Ctrl+S」变成两次 POST。
    event.stopPropagation();
    // **刻意不清**已排队的自动保存定时器（旧版 `app.js:1141-1153` 同样不清）：
    // 「打字 → 立刻 Ctrl+S」在两侧都是两次 POST——手动一次、约 1 秒后防抖一次。
    // 想「顺手改进」成取消，就会让两侧的请求序列对不上（Task 10 的编辑保存用例要比对这条）。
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
        {/* `data-document-status` 是这一格的锚点：pill 与按钮的文案常常取自同一个 key
            （「保存中」/「已保存」两处同字），没有锚点就只能靠结构猜。它同时让浏览器侧
            能直接读到状态，不必去看文案。 */}
        <span data-document-status={status}>
          <StatusPill tone={STATUS_TONE[status]}>{t(STATUS_LABEL_KEY[status])}</StatusPill>
        </span>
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
          onChange={onChange}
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
