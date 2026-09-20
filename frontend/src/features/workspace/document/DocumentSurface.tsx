import { useEffect } from "react";
import { StatusPill } from "@app/components/StatusPill";
import { t } from "@app/i18n";
import {
  noteUrl,
  selectActive,
  selectActiveStatus,
  useDocumentSessionStore,
  type DocumentSaveTarget,
  type DocumentStatus,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { serverMessage } from "../errors";

/**
 * 文档编辑面（**占位实现**：一个受控 textarea）。
 *
 * ⚠️ 这不是编辑器。**CodeMirror 6 是计划 6 的交付物**，编辑器的全部行为差异清单
 * （Tab/Enter 缩进、Markdown 续行、输入法合成、语法蒙层、滚动同步、撤销栈……）
 * 也在那份计划里产出。本切片只保证**会话状态机成立**：草稿、脏标记、保存、
 * 迟到响应被丢弃、正文不进 query cache。因此这里的 textarea 只做三件事：
 * 显示会话草稿、把输入写回会话、把保存按钮的点击转给会话。
 *
 * **本组件刻意不绑 `Ctrl/Cmd+S`**（Task 9 的收口，二选一里的 ①）：旧版只有**一处**
 * 全局监听（`app.js:1141-1145`）而编辑器并不自己绑，因此那一条绑定归
 * `@app/shell/use-global-shortcuts`。这里若再绑一处，一次按键会走两条路、各发一条
 * `POST /api/notes/<path>` —— 旧版没有这个请求序列，oracle 会报出来。收敛到全局之后，
 * 焦点不在编辑器里（树行、工具栏）按键同样保存，与旧版一致。
 *
 * **本组件不读正文**：读取由会话 store 在 `requestOpen` 时发起（按文档身份，见
 * `state/document-session.ts`）。因此组件的渲染/卸载/重挂都不会产生任何请求——
 * 这条正是「切项目时用旧路径去新项目读同一篇」「同一篇文档重挂发第二次 GET」
 * 两个缺陷的结构性解法。本文件只剩三件事：显示、写回、保存。
 *
 * **本组件不读正文、也不直接碰 service**：读取由会话 store 在 `requestOpen` 时发起，
 * 保存（手动与自动）由 store 的 `saveNow()` 执行。组件只做三件事：
 * 显示草稿、把输入写回会话（并武装防抖自动保存）、把用户的手动保存请求转给 store。
 *
 * 三条硬规则落到本文件：
 *
 * 1. **正文不进 query cache。** 本组件不 import react-query；打开路径上没有任何
 *    「因为 revision 变了/保存成功了而重读」的分支。设计 §8.2 记录的丢字 bug
 *    （保存 → revision 变化 → 重新拉取 → 覆盖缓冲区）就死在这一条上。
 * 2. **迟到的响应不覆盖草稿。** 保存用 reducer 的 CAS（`documentRefId` + `editVersion`），
 *    由 store 落地；**载荷**取自 `beginSave()` 捕获的那份请求，而不是渲染时再读一次
 *    DOM 或 state——这才是「不会把半截输入当成整篇写出去」的机制。
 * 3. **失败必须有文本。** 打开失败与保存失败都渲染 `role="alert"` 且带原因文案。
 *
 * `save` 这个 prop 是**测试注入点**：组件在挂载时把它登记给会话（`setDocumentSaver`），
 * 于是手动保存与自动保存走的是**同一条**路径。生产里它为空，store 用默认的
 * `documentService.save`。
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
   * 保存的注入点（测试用）。默认走 `documentService.save(target.projectId, target.path, content)`
   * ——组件里不写死 fetch，也不写死路径。
   *
   * **目标身份随载荷一起传**：自动保存的回落会保存「不是当前文档」的那一篇，若注入点只拿得到
   * 正文，它就会把候选的正文打到活动文档的路径上（一次静默错写）。
   */
  save?: (target: DocumentSaveTarget, content: string) => Promise<{ revisionId?: string | null }>;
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

  // 测试注入的保存实现交给会话：自动保存与手动保存必须走同一条路（否则两条路会漂移）。
  // 刻意**不做 cleanup**：StrictMode 的卸载/重挂会让「先清后设」的清理顺序反过来，
  // 把新实例刚登记的实现清掉；生产里这个值本来就是 undefined（store 用默认实现）。
  useEffect(() => {
    useDocumentSessionStore.getState().setDocumentSaver(save);
  }, [save]);

  const document = entry?.document ?? null;
  const draft = document ? String(document.snapshot.body ?? "") : "";
  const error = entry?.openError ?? document?.saveError ?? null;
  const errorText = error ? serverMessage(error) || t("common.error") : "";

  /** 手动保存（按钮与 Ctrl/Cmd+S）：载荷与落地全在 store 的 `saveNow()` 里。 */
  const runSave = () => useDocumentSessionStore.getState().saveNow();

  const onChange = (event: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = event.target.value;
    const session = useDocumentSessionStore.getState();
    session.edit(value);
    // 旧版 `index.html:9795` 的 `@input="autoSave(); …"`：**无条件武装**一次防抖保存
    // （`autoSave()` 不查脏，`app.js:11479`）。定时器只有一个、在 store 里，因此
    // 组件卸载/重挂/切换文档都不会让两个定时器并存（这正是组件级 ref 做不到的地方）。
    session.scheduleAutosave();
  };

  // `Ctrl/Cmd+S` 的绑定**不在这里**（Task 9 的收口 ①，理由见文件头注释）：本文件删掉了
  // 原先绑在 textarea 上的那一处，全局唯一绑定在 `@app/shell/use-global-shortcuts`。
  // 由此保住的两条旧版语义：①「打字 → 立刻 Ctrl+S」仍是两次 POST（手动一次 + 约 1 秒后
  // 防抖一次，全局那一处**刻意不清**已排队的定时器，旧版 `app.js:1141-1153` 同样不清）；
  // ② 焦点不在编辑器里时按 Ctrl/Cmd+S 也保存（旧版是 window 级监听）。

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
        <div role="alert" className="rounded-chip border border-red px-2 py-1 text-xs text-red">
          {errorText}
        </div>
      ) : null}

      {document ? (
        <textarea
          value={draft}
          onChange={onChange}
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
