import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';

import { forgetEditorState } from '../components/editor/editorStateCache';
import { MarkdownPreview } from '../components/editor/MarkdownPreview';
import { ReadingPreferences } from '../components/editor/ReadingPreferences';
import { activeHeadingIndex, parseHeadingsFromText } from '../components/editor/editorDecorations';
import { progressOf, readWritingStats, recordWords, writeWritingStats, type WritingProgress } from '../domain/writingStats';
import { useWritingPreferences } from '../state/writingPreferences';
import { RemoteChange } from '../components/editor/RemoteChange';
import { DocumentTree } from '../components/tree/DocumentTree';
import { Button as HeroButton, ToggleButton } from '@heroui/react';
import { ArrowLeft, EditPencil, Expand, Eye, FloppyDisk, LayoutLeft, LayoutRight, List, MoreHoriz, Page, SidebarCollapse, SidebarExpand, Xmark } from 'iconoir-react';
import { WorkspaceEmptyState } from '../components/ui/WorkspaceEmptyState';
import { mediaUrl } from '../domain/preview';
import { shouldOverlayDockTree } from '../domain/layout';
import { handleFocusTrapKey } from '../lib/focusTrap';
import { textStats } from '../domain/markdown';
import { draftRecoveryDecision } from '../domain/recovery';
import { useDocumentsStore, type DocumentDraft } from '../state/documents';
import { recoveryStore } from '../services/recovery';
import { readDocument } from '../services/documents';
import { fetchChapterWordTarget, saveChapterWordTarget, fetchChapters } from '../services/story';
import { fetchWordCount } from '../services/delivery';
import { useOpenPathRequest } from './useOpenRequest';
import { useTreeStore } from '../state/tree';
import { ChapterStatusAction } from '../features/chapters/ChapterStatusAction';

type ChapterContractGoal = { id: string; text: string };

/**
 * 当前章的契约目标与作者备注（2026-12-08）。
 *
 * 契约确实进了模型上下文（`context_builder.py` 把它当"当前章节契约"注入），但此前只出现在
 * Agent 面板的章节任务卡和蓝图面的"作者备注"里 —— 而作者真正需要它的时刻是**正在写这一章**。
 * 写到第三章想确认"系统提示能不能加表情"，得切到蓝图面去翻。
 *
 * 这里只读：契约的写入仍走 `manage_chapter` / 蓝图采用，不在文稿面提供编辑入口。
 */
function chapterContractOf(contract: Record<string, unknown> | undefined): {
  goals: ChapterContractGoal[];
  notes: string;
} {
  if (!contract) return { goals: [], notes: '' };
  const rawGoals = contract.goals;
  const goals = Array.isArray(rawGoals)
    ? rawGoals.flatMap((item) => {
        if (!item || typeof item !== 'object') return [];
        const goal = item as Record<string, unknown>;
        return typeof goal.text === 'string' && goal.text.trim()
          ? [{ id: typeof goal.id === 'string' ? goal.id : goal.text, text: goal.text }]
          : [];
      })
    : [];
  const notes = typeof contract.author_notes === 'string' ? contract.author_notes.trim() : '';
  return { goals, notes };
}

function createLazyMarkdownEditor() {
  return lazy(() => import('../components/editor/MarkdownEditor').then(({ MarkdownEditor }) => ({
    default: MarkdownEditor,
  })));
}

const InitialMarkdownEditor = createLazyMarkdownEditor();
import { useStorySyncNoticeStore } from '../state/storySync';
import { StorySyncNotice } from '../features/story/StorySyncNotice';
import { manualSave, useAutosave } from './useAutosave';
import { useDraftRecovery, useRecoveryCleanup } from './useDraftRecovery';
import { useRemoteWatch } from './useRemoteWatch';
import { cn } from '../lib/utils';
import { evidenceMatchesSourceRevision, locateEvidenceRange } from '../domain/evidenceRange';
import type { EvidenceSelection } from '../state/documents';

type Feedback = { tone: 'ok' | 'warn' | 'error'; text: string };
const toolbarActionClass = 'inline-flex! h-11! min-h-11! sm:h-8! sm:min-h-8! min-w-0! items-center! justify-center! gap-2! rounded-control! px-2! text-ui! font-medium! shadow-none!';
const toolbarIconClass = 'inline-flex! size-11! sm:size-8! min-w-0! shrink-0 items-center! justify-center! rounded-control! p-0! text-ink-2! shadow-none! hover:bg-hover';

/**
 * The right-hand document workspace. It renders the *one* document state owner
 * (`state/documents`), so collapsing or maximizing changes nothing about the
 * draft, selection or scroll position (main plan §3.2), and the CodeMirror view
 * is created once for the dock rather than per document.
 *
 * Sizing is owned by ProjectShell; this component only fills its wrapper.
 */
export function DocumentDock({
  projectId,
  autosaveDelayMs = 1_000,
  maximized,
  onToggleMaximize,
  onOpenBlueprint,
  onDiscussChapter,
  onReviewChapter,
  onClose,
  dockSide = 'right',
  treeWidthPx = 200,
  onToggleDockSide,
  dockSideLockedReason = null,
  focused = false,
  onToggleFocus,
  onReturnWriting,
  onQuickOpen,
}: {
  onQuickOpen?: () => void;
  onReturnWriting?: () => void;
  focused?: boolean;
  onToggleFocus?: () => void;
  projectId: string;
  /** Idle time before a draft is written; `GET /api/config` → autosaveDelayMs. */
  autosaveDelayMs?: number;
  maximized: boolean;
  onToggleMaximize: () => void;
  /** 打开本章蓝图（B13）：由 shell 切面并带上这一章的作用域。 */
  onOpenBlueprint?: (chapterId: string) => void;
  /** 「讨论本章」：预填一句话给 agent，不替作者发送（B13）。 */
  onDiscussChapter?: (chapterId: string, title: string) => void;
  /**
   * 「审阅已保存正文」：审的是**已保存版本**，所以带出那一版的 id（草稿脏时尤其要说清）。
   */
  onReviewChapter?: (chapterId: string, savedRevisionId: string | null) => void;
  onClose: () => void;
  /** 草稿树那一栏的宽度（`domain/layout.dockTreeWidth(dockWidthPx)`）。 */
  treeWidthPx?: number;
  /** 写作区在会话栏的哪一边（`state/layout`，跟项目存在本地）。 */
  dockSide?: 'right' | 'left';
  onToggleDockSide?: () => void;
  /** 只显示一栏时停靠方向不可用：按钮置灰，理由保留在提示属性里。 */
  dockSideLockedReason?: string | null;
}) {
  const openDocuments = useDocumentsStore((state) => state.openDocuments);
  const scopedDocuments = useMemo(() => openDocuments.filter(document => !document.projectId || document.projectId === projectId), [openDocuments, projectId]);
  const activeDocumentId = useDocumentsStore((state) => state.activeDocumentId);
  const setActive = useDocumentsStore((state) => state.setActive);
  const updateDraft = useDocumentsStore((state) => state.updateDraft);
  const setSelection = useDocumentsStore((state) => state.setSelection);
  const setScrollTop = useDocumentsStore((state) => state.setScrollTop);
  const requestClose = useDocumentsStore((state) => state.requestClose);
  const openDocument = useDocumentsStore((state) => state.openDocument);
  const recoverDraft = useDocumentsStore((state) => state.recoverDraft);
  const proposeRecovery = useDocumentsStore((state) => state.proposeRecovery);
  const recoveryPrompt = useDocumentsStore((state) => state.recoveryPrompt);
  const editorSelectionRequest = useDocumentsStore((state) =>
    state.editorSelectionRequest?.documentId === activeDocumentId ? state.editorSelectionRequest : null,
  );

  const saveState = useDocumentsStore((state) =>
    activeDocumentId ? state.saveStates[activeDocumentId] : undefined,
  );
  const conflictFor = useDocumentsStore((state) => state.conflictFor);
  // The promotion the save executor settled for this document, if any. Passing it down is
  // what turns "the store knows" into "the editor actually applied it".
  const editorEditRequest = useDocumentsStore((state) =>
    activeDocumentId ? state.editorEditRequests[activeDocumentId] ?? null : null,
  );
  const [preview, setPreview] = useState(false);
  const [showLineNumbers, setShowLineNumbers] = useState(false);
  /** 文档内大纲：长章里"跳到第二节"是最高频的动作，默认收起以免挤占正文。 */
  const [outlineOpen, setOutlineOpen] = useState(false);
  /** 本章字数目标（服务端按章存；读不到就当没设）。 */
  const [chapterTarget, setChapterTarget] = useState<number | null>(null);
  const [targetDraft, setTargetDraft] = useState('');
  const [targetEditing, setTargetEditing] = useState(false);
  /** 今日字数与连续天数：本机统计，按字数净增量累计。 */
  const [writingProgress, setWritingProgress] = useState<WritingProgress>(() => progressOf(readWritingStats()));
  const readingPreferences = useWritingPreferences(state => state.preferences);
  /** 草稿树开合（Figma 017）：这是这一栏自己的摆法，跟文稿栏宽度无关。 */
  const [treeCollapsed, setTreeCollapsed] = useState(false);
  /**
   * UI-05：窄窗口里正文优先。文件树不再是常驻侧栏，而是按需覆盖层。
   *
   * 判据是**窗口**宽度（`shouldOverlayDockTree`），不是文稿栏自己多宽：旧规则拿
   * 文稿栏 `< 760` 当窄，1440 窗口下文稿栏默认 676px，于是每一台笔记本一开文稿
   * 就把树变成浮层、压住正文首行 269px（2026-11-22 实测）。窗口回到宽屏时保持
   * 作者的显式选择，不偷偷改回去。
   */
  const dockRef = useRef<HTMLElement>(null);
  const narrowRef = useRef(false);
  const [narrow, setNarrow] = useState(false);
  useLayoutEffect(() => {
    const element = dockRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const applyWidth = (width: number) => {
      if (width <= 0) return;
      const next = shouldOverlayDockTree(window.innerWidth, width);
      const entering = next && !narrowRef.current;
      narrowRef.current = next;
      setNarrow(next);
      if (entering && (window.innerWidth < 480 || useDocumentsStore.getState().activeDocumentId)) setTreeCollapsed(true);
    };
    // Decide before the first paint: a reopened manuscript must not flash its directory.
    const style = getComputedStyle(element);
    applyWidth(element.getBoundingClientRect().width - parseFloat(style.paddingLeft || '0') - parseFloat(style.paddingRight || '0'));
    const observer = new ResizeObserver((entries) => applyWidth(entries[0]?.contentRect.width ?? element.clientWidth));
    observer.observe(element);
    // 窗口变宽/变窄也要重判：只观察文稿栏会漏掉"窗口从 900 拉到 1440"这一档。
    const onWindowResize = () => applyWidth(element.clientWidth);
    window.addEventListener('resize', onWindowResize);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', onWindowResize);
    };
  }, []);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const active = scopedDocuments.find((document) => document.documentId === activeDocumentId);
  /**
   * 文稿 → 章身份（B13）：只从服务端章节目录的 `note_path` 映射，不用文件名/标题猜。
   * 没有回调（没接蓝图面）就不取、也不画这个动作。
   */
  const [chapterByPath, setChapterByPath] = useState<
    Record<
      string,
      {
        id: string;
        title: string;
        status: string;
        savedRevisionId: string | null;
        contract: Record<string, unknown>;
        path: string;
      }
    >
  >({});
  const [chapterStatusEpoch, setChapterStatusEpoch] = useState(0);
  const chapterMenu = useRef<HTMLDetailsElement>(null);
  const toggleFocus = useCallback(() => {
    if (chapterMenu.current) chapterMenu.current.open = false;
    onToggleFocus?.();
    requestAnimationFrame(() => dockRef.current?.querySelector<HTMLElement>('.cm-content')?.focus());
  }, [onToggleFocus]);
  useEffect(() => {
    if (!focused) return;
    const exit = (event: KeyboardEvent) => {
      const overlay = Array.from(document.querySelectorAll('[role="dialog"], [role="alertdialog"], dialog[open], .cm-search')).some(node => !node.closest('[hidden], [inert]') && getComputedStyle(node).display !== 'none');
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || chapterMenu.current?.open || overlay) return;
      event.preventDefault();
      event.stopPropagation();
      toggleFocus();
    };
    window.addEventListener('keydown', exit, true);
    return () => window.removeEventListener('keydown', exit, true);
  }, [focused, toggleFocus]);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      const menu = chapterMenu.current;
      if (!menu?.open || document.querySelector('[role="alertdialog"]') || menu.contains(event.target as Node)) return;
      menu.open = false;
    };
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, []);
  /**
   * 覆盖层态的文件树是一层浮起来的抽屉，必须有出口：Escape 关、Tab 不逃到背后页面。
   * 并排态（`narrow === false`）不挂这些监听 —— 那时树是版面的一部分，不是浮层。
   */
  const treeOverlayOpen = narrow && !treeCollapsed && !focused;
  const treePanelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!treeOverlayOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) {
        // 菜单/对话框自己先处理 Escape；它们开着时这一层不该抢。
        // 注意排除树自己：覆盖态的树本身就是 `role="dialog"`。
        const blocking = Array.from(
          document.querySelectorAll('[role="dialog"], [role="alertdialog"], dialog[open]'),
        ).some((node) => node !== treePanelRef.current && !node.closest('[hidden], [inert]'));
        if (blocking) return;
        event.preventDefault();
        setTreeCollapsed(true);
        return;
      }
      if (handleFocusTrapKey(event, treePanelRef.current)) event.preventDefault();
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => document.removeEventListener('keydown', onKeyDown, true);
  }, [treeOverlayOpen]);
  const wantsChapterActions = Boolean(onOpenBlueprint || onDiscussChapter || onReviewChapter);
  useEffect(() => {
    if (!wantsChapterActions) return;
    let mounted = true;
    void fetchChapters(projectId)
      .then((result) => {
        if (!mounted || result.kind !== 'ok') return;
        setChapterByPath(
          Object.fromEntries(
            result.chapters.map((row) => [
              row.note_path,
              {
                id: row.id,
                title: row.title || row.note_path,
                status: row.status ?? 'planned',
                savedRevisionId: row.current_revision_id ?? null,
                contract: row.contract ?? {},
                path: row.note_path,
              },
            ]),
          ),
        );
      })
      .catch(() => {});
    return () => { mounted = false; };
  }, [wantsChapterActions, projectId, chapterStatusEpoch]);
  const chapterForActive = active ? chapterByPath[active.path] ?? null : null;
  const activeContract = useMemo(
    () => chapterContractOf(chapterForActive?.contract),
    [chapterForActive?.contract],
  );
  const hasContract = activeContract.goals.length > 0 || Boolean(activeContract.notes);
  /**
   * 上一章/下一章（2026-12-08）：写完第三章想接着写第四章，此前得回文件树点。
   * 顺序用服务端章节表的 `note_path` 自然序（`fetchChapters` 返回的就是那个顺序），
   * 不按标题或文件名猜。
   */
  /**
   * 全书进度（2026-12-08）：此前写作热力图只在"还没开始对话"的空态出现
   * （`AgentWorkspace.tsx` 的 `sessionId === null`），真正在写的时候看不到这周写了多少。
   * 这里放一行全书字数与目标，读不到就明说读不到。
   */
  const [projectProgress, setProjectProgress] = useState<
    { kind: 'loading' } | { kind: 'ready'; words: number; target: number | null } | { kind: 'failed' }
  >({ kind: 'loading' });
  useEffect(() => {
    let cancelled = false;
    setProjectProgress({ kind: 'loading' });
    void fetchWordCount(projectId).then((result) => {
      if (cancelled) return;
      if (result.kind === 'ok') {
        setProjectProgress({
          kind: 'ready',
          words: result.report.total.words,
          target: result.report.target?.words ?? null,
        });
      } else {
        setProjectProgress({ kind: 'failed' });
      }
    });
    return () => { cancelled = true; };
  }, [projectId]);

  const activeDraft = active?.draft;
  const activeSelectionStart = active?.selection?.start ?? 0;

  /** 当前文档的标题列表；随草稿变化重算，不因光标或滚动重新解析。 */
  const outlineEntries = useMemo(
    () => (activeDraft !== undefined ? parseHeadingsFromText(activeDraft) : []),
    [activeDraft],
  );
  const activeOutlineIndex = useMemo(
    () => (activeDraft !== undefined ? activeHeadingIndex(outlineEntries, activeSelectionStart) : -1),
    [activeDraft, activeSelectionStart, outlineEntries],
  );

  const jumpToHeading = useCallback((offset: number) => {
    if (!activeDocumentId) return;
    useDocumentsStore.getState().requestEditorSelection(
      activeDocumentId,
      { start: offset, end: offset },
      Date.now(),
    );
  }, [activeDocumentId]);

  useEffect(() => {
    const chapterId = chapterForActive?.id;
    setChapterTarget(null);
    setTargetEditing(false);
    if (!chapterId) return;
    let cancelled = false;
    void fetchChapterWordTarget(projectId, chapterId).then((result) => {
      if (cancelled || result.kind !== 'ok') return;
      setChapterTarget(result.words);
    });
    return () => { cancelled = true; };
  }, [projectId, chapterForActive?.id]);

  const saveTarget = useCallback(async (words: number | null) => {
    const chapterId = chapterForActive?.id;
    if (!chapterId) return;
    const result = await saveChapterWordTarget(projectId, chapterId, words);
    if (result.kind === 'ok') {
      setChapterTarget(result.words);
      setTargetEditing(false);
    }
  }, [chapterForActive?.id, projectId]);

  const chapterNeighbours = useMemo(() => {
    if (!chapterForActive) return { previous: null, next: null };
    const ordered = Object.values(chapterByPath).sort((left, right) =>
      left.path.localeCompare(right.path, 'zh-CN', { numeric: true }),
    );
    const index = ordered.findIndex((row) => row.id === chapterForActive.id);
    if (index < 0) return { previous: null, next: null };
    return {
      previous: index > 0 ? ordered[index - 1] : null,
      next: index < ordered.length - 1 ? ordered[index + 1] : null,
    };
  }, [chapterByPath, chapterForActive]);
  const dockSideHint = dockSideLockedReason
    ?? `现在在${dockSide === 'left' ? '左' : '右'}边；按一下换到另一边。`;

  useDraftRecovery(projectId, scopedDocuments);
  useRecoveryCleanup();
  const recheckRemote = useRemoteWatch({ projectId });
  // Paused while a conflict is on screen: the author decides, not the timer.
  useAutosave({ projectId, delayMs: autosaveDelayMs, enabled: !scopedDocuments.some(document => document.documentId === conflictFor) });

  // Sync notices are keyed by project: switching projects must not leave the previous
  // project's pending state on screen (nor keep it in memory).
  useEffect(() => {
    useStorySyncNoticeStore.getState().retainProject(projectId);
  }, [projectId]);

  // Opening a document also looks for a recovery record written by this browser.
  const openFromTree = useCallback(
    async (
      entry: { documentId: string; path: string },
      evidence?: EvidenceSelection,
      requestToken?: number,
    ) => {
      const documentAtReadStart = useDocumentsStore.getState().openDocuments.find(
        (document) => document.documentId === entry.documentId,
      );
      const result = await readDocument(projectId, entry.documentId);
      if (result.kind === 'ok') {
        // The path the backend answers with wins over the one the tree row carried: a
        // rename that landed while the tree was stale must not re-open the old name.
        openDocument({
          projectId,
          documentId: entry.documentId,
          path: result.path,
          content: result.content,
          fingerprint: result.fingerprint,
        });
        if (narrowRef.current) setTreeCollapsed(true);
        if (documentAtReadStart && !documentAtReadStart.dirty) {
          // Reopening the same tab normally just focuses it. A server read is also an
          // explicit version check: absorb it only if that tab remains on the base
          // captured before the GET. A concurrent save/remote refresh must win over a
          // delayed old response; applyServerVersion also leaves dirty author text untouched.
          useDocumentsStore.getState().applyServerVersion(
            entry.documentId,
            result.content,
            result.fingerprint,
            documentAtReadStart.baseFingerprint,
          );
        }
        const local = await recoveryStore.load(projectId, entry.documentId).catch(() => null);
        const decision = draftRecoveryDecision(local, {
          content: result.content,
          fingerprint: result.fingerprint,
        });
        if (decision.kind === 'restore' && local) {
          recoverDraft(entry.documentId, local.draft);
        } else if (decision.kind === 'ask' && local) {
          proposeRecovery(entry.documentId, local.draft, local.savedAt);
        } else if (decision.kind === 'discard' && local) {
          await recoveryStore.remove(projectId, entry.documentId).catch(() => {});
        }
        if (evidence && requestToken !== undefined) {
          const draft = useDocumentsStore.getDraft(entry.documentId);
          if (!evidenceMatchesSourceRevision(evidence, result.fingerprint, draft)) {
            setFeedback({ tone: 'warn', text: '审稿证据对应的章节版本已变化，已打开当前文稿但未定位。' });
          } else {
            const range = draft ? locateEvidenceRange(draft.draft, evidence) : null;
            if (range) {
              useDocumentsStore.getState().requestEditorSelection(entry.documentId, range, requestToken);
            } else {
              setFeedback({ tone: 'warn', text: '当前文稿与审稿引文不一致，未定位；未保存内容保持不变。' });
            }
          }
        }
        return;
      }
      // A failed read must not look like a dead click. The tree owns the only status
      // line the author is looking at, so the reason goes there.
      useTreeStore.setState({
        lastError:
          result.kind === 'unauthorized' ? '需要登录后才能打开文档' : `无法打开 ${entry.path}：${result.detail}`,
      });
    },
    [projectId, openDocument, recoverDraft, proposeRecovery],
  );

  // Another panel (T18: the story face) asked to see a path it did not open itself.
  useOpenPathRequest({
    projectId,
    resolve: (path) => {
      const entry = useTreeStore.getState().findEntry(path);
      return entry && entry.kind === 'document' && entry.documentId
        ? { documentId: entry.documentId, path: entry.path }
        : null;
    },
    onOpen: (entry, request) => {
      if (request.selection) setPreview(false);
      return openFromTree(entry, request.selection, request.token);
    },
    onMissing: (path) => setFeedback({ tone: 'warn', text: `项目里找不到 ${path}` }),
  });

  const saveNow = useCallback(async () => {
    const draft = useDocumentsStore.getDraft(activeDocumentId ?? '');
    if (!draft) return;
    if (!draft.dirty) {
      setFeedback({ tone: 'ok', text: '没有需要保存的修改' });
      return;
    }
    // One executor per document: this joins whatever the debounce already has on the
    // wire instead of minting a second write (Task 5 Step 6 / Task 6 Step 4).
    const result = await manualSave(draft.documentId);
    switch (result.kind) {
      case 'saved':
        setFeedback({
          tone: 'ok',
          text: result.replayed
            ? '已保存（同一操作已记录，未重复写入）'
            : result.receiptPhase === 'synced'
              ? '已保存；手写条目已补 marker'
              : '已保存',
        });
        break;
      case 'queued':
        setFeedback({ tone: 'warn', text: '当前版本正在保存，这段修改会紧接着发出去' });
        break;
      case 'no-changes':
        setFeedback({ tone: 'ok', text: '没有需要保存的修改' });
        break;
      case 'blocked':
        setFeedback({
          tone: 'warn',
          text:
            result.reason === 'story-sync-pending'
              ? '规则同步待处理：先处理它再保存这一版'
              : '正在确认服务器版本，稍后再保存',
        });
        break;
      case 'conflict':
        // The server moved on. The draft stays dirty and untouched; §5.1 forbids
        // an overwrite, and the compare/merge surface is T12's.
        setFeedback({ tone: 'warn', text: '服务器上已有新版本，你的草稿未被覆盖' });
        break;
      case 'unknown':
        setFeedback({ tone: 'warn', text: '保存结果未知：先查询该操作，不要盲目重试' });
        break;
      case 'unauthorized':
        setFeedback({ tone: 'error', text: '需要登录后才能保存' });
        break;
      default:
        setFeedback({ tone: 'error', text: `保存失败：${result.detail}` });
    }
  }, [activeDocumentId]);

  const closeDocument = (documentId: string) => {
    const outcome = requestClose(documentId);
    if (outcome === 'needs-confirmation') {
      // No modal here: the caller must decide, and the draft stays put.
      window.alert?.('该文档有未保存修改，先保存或明确放弃。');
      return;
    }
    forgetEditorState(documentId);
    void recoveryStore.remove(projectId, documentId).catch(() => {});
  };

  const stats = useMemo(() => textStats(active?.draft ?? ''), [active?.draft]);

  /**
   * 今日字数：只在"当前文稿的字数"变化时记一笔。基线按文稿分开，所以切章不会把
   * 上一章的字算进来，删字也不会从今天扣（口径写在 `domain/writingStats`）。
   */
  useEffect(() => {
    if (!activeDocumentId) return;
    setWritingProgress((current) => {
      const recorded = recordWords(readWritingStats(), activeDocumentId, stats.words);
      writeWritingStats(recorded.stats);
      return recorded.progress.today === current.today && recorded.progress.streak === current.streak
        ? current
        : recorded.progress;
    });
  }, [activeDocumentId, stats.words]);

  return (
    <section
      id="document-panel"
      ref={dockRef}
      aria-label="文稿工作区"
      data-focus-mode={focused ? 'true' : 'false'}
      style={{ '--manuscript-size': `${readingPreferences.fontSize}px`, '--manuscript-leading': readingPreferences.lineHeight, '--reading-max': `${readingPreferences.width}px` } as CSSProperties}
      className="@container relative flex h-full min-h-0 min-w-0 flex-col gap-3 overflow-hidden rounded-window bg-page-v2 p-3 text-ink shadow-figma-workspace md:p-4"
    >
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-2">

        <ToggleButton
          variant="ghost"
          size="sm"
          aria-label={treeCollapsed ? '展开草稿树' : '收起草稿树'}
          aria-expanded={!treeCollapsed}
          aria-controls="document-tree-panel"
          aria-description={treeCollapsed ? '展开草稿树（作者嫌正文太窄时收着）' : '收起草稿树，把宽度还给正文'}
          isSelected={treeCollapsed}
          onChange={() => setTreeCollapsed((collapsed) => !collapsed)}
          className={cn('h-11! w-11! sm:h-8! sm:w-8! shrink-0 rounded-control! bg-field p-0! text-ink-2 shadow-none hover:bg-hover', focused && 'hidden!')}
        >
          <SidebarExpand className={treeCollapsed ? 'size-4' : 'size-4 hidden'} aria-hidden />
          <SidebarCollapse className={treeCollapsed ? 'size-4 hidden' : 'size-4'} aria-hidden />
        </ToggleButton>
        <h2 className="text-title font-semibold">文稿</h2>
        {focused ? <span className="text-meta text-ink-3">专注</span> : null}
        {onReturnWriting ? <HeroButton variant="ghost" size="sm" onPress={onReturnWriting} aria-label="返回写作文稿" className="min-h-11! text-ui! sm:min-h-8!">返回写作</HeroButton> : null}
        <div role="group" aria-label="文稿操作" className="ml-auto flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
          <div className="flex items-center gap-2">
          <ToggleButton
            variant="ghost"
            size="sm"
            className={cn(toolbarActionClass, 'border border-line bg-field text-ink-2 hover:bg-hover')}
            onChange={setPreview}
            isSelected={preview}
            isDisabled={!active}
          >
            {preview ? <EditPencil className="size-4 shrink-0" aria-hidden /> : <Eye className="size-4 shrink-0" aria-hidden />}
            <span>{preview ? '编辑' : '预览'}</span>
          </ToggleButton>
          {/* 自动保存一直开着（底部状态栏写着「已同步」/「保存中」）。这一颗是手动
              兜底，不该占主按钮的位置——主按钮给人一种"不点就不存"的错觉。 */}
          <HeroButton
            className={toolbarActionClass}
            variant="tertiary"
            size="sm"
            onPress={() => void saveNow()}
            isDisabled={!active}
          >
            <FloppyDisk className="size-4 shrink-0" aria-hidden /><span>保存</span>
          </HeroButton>
          </div>
          <div role="group" aria-label="文稿布局" className="flex items-center gap-1 border-l border-line pl-2">
          {/* 窄屏工具条只有一行，放不下这一颗；那里改从「文稿更多选项」里开。 */}
          <ToggleButton
            variant="ghost"
            size="sm"
            className={cn(toolbarIconClass, 'hidden! sm:inline-flex!')}
            aria-label="文档大纲"
            isSelected={outlineOpen}
            isDisabled={!active || outlineEntries.length === 0}
            onChange={() => setOutlineOpen((open) => !open)}
          >
            <List className="size-4" aria-hidden />
          </ToggleButton>
          <span className="inline-flex" title={focused ? '退出专注写作（Esc）' : maximized ? '返回任务，保留当前文稿' : '放大文稿'}>
          <ToggleButton className={toolbarIconClass} variant="ghost" size="sm" onChange={focused ? toggleFocus : onToggleMaximize} isSelected={focused || maximized} aria-label={focused ? '退出专注' : maximized ? '返回任务' : '放大'}>
            {maximized ? <ArrowLeft className="size-4" aria-hidden /> : <Expand className="size-4" aria-hidden />}
          </ToggleButton>
          </span>
          <details ref={chapterMenu} className="relative" onKeyDown={(event) => {
            if (event.key === 'Escape') { event.currentTarget.open = false; event.currentTarget.querySelector('summary')?.focus(); event.stopPropagation(); }
          }}>
            <summary role="button" aria-label="文稿更多选项" title="文稿更多选项" className="flex size-11 sm:size-8 cursor-pointer list-none items-center justify-center rounded-control text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden"><MoreHoriz className="size-4" aria-hidden /></summary>
            <div className="absolute top-full right-0 z-30 mt-2 flex max-h-[calc(100dvh-160px)] w-64 max-w-[calc(100vw-80px)] flex-col items-stretch gap-1 overflow-y-auto overscroll-contain rounded-card border border-line bg-surface p-2 shadow-overlay [&>button]:h-auto [&>button]:min-h-11 [&>button]:w-full [&>button]:justify-start [&>button]:whitespace-normal [&>button]:py-2">
          <p className="px-2 text-meta text-ink-3">阅读与布局</p>
          {onQuickOpen ? <HeroButton variant="ghost" size="sm" onPress={() => { if (chapterMenu.current) chapterMenu.current.open = false; onQuickOpen(); }} className="flex! min-h-11! w-full! justify-start! px-2! text-ui!">搜索与跳转</HeroButton> : null}
          {onToggleFocus ? <HeroButton variant="ghost" size="sm" isDisabled={!active} onPress={toggleFocus} className="flex! min-h-11! w-full! justify-start! px-2! text-ui!">{focused ? '退出专注写作' : '专注写作'}</HeroButton> : null}
          <ToggleButton
            variant="ghost"
            size="sm"
            isSelected={outlineOpen}
            isDisabled={!active || outlineEntries.length === 0}
            onChange={() => { setOutlineOpen((open) => !open); if (chapterMenu.current) chapterMenu.current.open = false; }}
            className="flex! min-h-11! w-full! items-center! justify-start! gap-2! rounded-control! px-2! text-ui! font-normal!"
          >
            <span aria-hidden className="inline-flex size-4 shrink-0 items-center justify-center rounded-chip border border-line-strong text-accent-ink">{outlineOpen ? '✓' : ''}</span><span>文档大纲</span>
          </ToggleButton>
          <ReadingPreferences />
          <ToggleButton variant="ghost" size="sm" isSelected={showLineNumbers} onChange={setShowLineNumbers} className="flex! min-h-11! w-full! items-center! justify-start! gap-2! rounded-control! px-2! text-ui! font-normal!">
            <span aria-hidden className="inline-flex size-4 shrink-0 items-center justify-center rounded-chip border border-line-strong text-accent-ink">{showLineNumbers ? '✓' : ''}</span><span>显示行号</span>
          </ToggleButton>
        <span className="block" title={dockSideHint}>
          <ToggleButton
            variant="ghost"
            size="sm"
            aria-label="文稿栏停靠方向"
            aria-description={dockSideHint}
            isSelected={dockSide === 'left'}
            isDisabled={dockSideLockedReason !== null || onToggleDockSide === undefined}
            onChange={() => onToggleDockSide?.()}
            className="flex! h-auto! min-h-11! w-full! items-center! justify-start! gap-2! rounded-control! bg-transparent! px-2! py-2! text-ui! text-ink-2 shadow-none hover:bg-hover"
          >
            {dockSide === 'left' ? <LayoutLeft className="size-4" aria-hidden /> : <LayoutRight className="size-4" aria-hidden />}
            停靠在{dockSide === 'left' ? '左侧' : '右侧'}
          </ToggleButton>
        </span>
          {dockSideLockedReason ? <p className="px-2 pb-2 text-meta text-ink-3">仅并排显示时可调整停靠方向。</p> : null}
          {chapterForActive ? <p className="border-t border-line-soft px-2 pt-2 text-meta text-ink-3">本章操作</p> : null}
          {onOpenBlueprint && chapterForActive ? (
            <HeroButton
              variant="tertiary"
              size="sm"
              onPress={() => { if (chapterMenu.current) chapterMenu.current.open = false; onOpenBlueprint(chapterForActive.id); }}
              aria-label="打开本章蓝图"
            >
              本章蓝图
            </HeroButton>
          ) : null}
          {onDiscussChapter && chapterForActive ? (
            <HeroButton
              variant="tertiary"
              size="sm"
              onPress={() => { if (chapterMenu.current) chapterMenu.current.open = false; onDiscussChapter(chapterForActive.id, chapterForActive.title); }}
              aria-label="讨论本章"
            >
              讨论本章
            </HeroButton>
          ) : null}
          {onReviewChapter && chapterForActive ? (
            <HeroButton
              variant="tertiary"
              size="sm"
              onPress={() => { if (chapterMenu.current) chapterMenu.current.open = false; onReviewChapter(chapterForActive.id, chapterForActive.savedRevisionId); }}
              aria-label={
                chapterForActive.savedRevisionId
                  ? `审阅已保存正文 ${chapterForActive.title}（保存版本 ${chapterForActive.savedRevisionId}）`
                  : `审阅已保存正文 ${chapterForActive.title}`
              }
              aria-description="审的是服务器上已保存的那一版；屏幕上未保存的修改不在这次审阅里。"
            >
              {/* 脏稿就在旁边时，按钮自己把这件事说出来，不靠作者去猜。 */}
              {active?.dirty ? '审阅已保存正文（不含未保存修改）' : '审阅已保存正文'}
            </HeroButton>
          ) : null}
          {chapterForActive ? <ChapterStatusAction projectId={projectId} chapterId={chapterForActive.id} status={chapterForActive.status} onChanged={() => setChapterStatusEpoch((value) => value + 1)} /> : null}
            </div>
          </details>
          <span className="inline-flex" title="收起文稿，保留草稿">
          <HeroButton className={toolbarIconClass} variant="ghost" size="sm" onPress={onClose} aria-label="收起文稿工作区">
            <Xmark className="size-4" aria-hidden />
          </HeroButton>
          </span>
          </div>
        </div>
      </header>

      {!focused ? <DocumentTabs
        documents={scopedDocuments}
        titles={chapterByPath}
        activeDocumentId={activeDocumentId}
        onSelect={setActive}
        onClose={closeDocument}
      /> : null}

      <RemoteChange documentId={active?.documentId ?? null} onRecheck={() => void recheckRemote()} />

      {/* Mounted at the place saving actually happens, and keyed by project + document so
          a notice can never be read under the wrong project. It offers "open the
          manuscript" and a read-only requery — no pairing picker, no auto-repair. */}
      <StorySyncNotice
        projectId={projectId}
        documentId={active?.documentId ?? null}
        documentPath={active?.path ?? null}
        onOpenManuscript={(path) => void openByPath(path)}
      />

      {recoveryPrompt && scopedDocuments.some(document => document.documentId === recoveryPrompt.documentId) && (
        <RecoveryPrompt
          prompt={recoveryPrompt}
          onAccept={() => useDocumentsStore.getState().acceptRecovery()}
          onDismiss={() => {
            const documentId = recoveryPrompt.documentId;
            useDocumentsStore.getState().dismissRecovery();
            void recoveryStore.remove(projectId, documentId).catch(() => {});
          }}
        />
      )}

      <div className="relative flex min-h-0 flex-1 gap-3">
        {treeOverlayOpen ? (
          // 覆盖层的遮罩：点它收起目录。它同时是"背后正文此刻不可点"的视觉交代 ——
          // 没有遮罩时，作者会以为浮层旁边那块正文还能直接编辑。
          <button
            type="button"
            aria-label="收起目录并回到正文"
            data-testid="dock-tree-scrim"
            onClick={() => setTreeCollapsed(true)}
            // `/55` 而不是 `/40`：`prefers-reduced-transparency` 在当前 Chromium 里
            // 不生效（2026-11-23 实测），所以默认值必须自己够清楚。
            className="absolute inset-0 z-10 cursor-default rounded-card bg-canvas/55"
          />
        ) : null}
        {treeCollapsed || focused ? null : (
          // No `hidden md:flex` here: below 768px the tree was the only way to reach a
          // file, and hiding it left a narrow-window author with a document workspace
          // they could not open anything in. The header's collapse button is the
          // affordance for making room.
          <div
            id="document-tree-panel"
            ref={treePanelRef}
            data-testid="dock-tree"
            role={narrow ? 'dialog' : undefined}
            aria-modal={narrow ? true : undefined}
            aria-label={narrow ? '草稿树' : undefined}
            className={
              narrow
                ? 'absolute inset-y-0 left-0 z-20 flex min-h-0 w-[min(18rem,85%)] shrink-0 overflow-hidden rounded-card border border-line bg-surface shadow-overlay'
                : 'flex min-h-0 shrink-0 overflow-hidden'
            }
            style={narrow ? undefined : { width: treeWidthPx }}
          >
            <DocumentTree projectId={projectId} onOpenDocument={openFromTree} />
          </div>
        )}
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-card bg-surface shadow-card" data-testid="manuscript-paper">
          {active ? (
            <>
              <header className="shrink-0 border-b border-line-soft">
                <div className="mx-auto w-full max-w-[var(--reading-max)] px-[clamp(16px,3cqi,40px)] py-4">
                <h3 className="truncate text-title font-semibold" title={chapterForActive?.title || active.path}>{chapterForActive?.title || active.path.split('/').pop()?.replace(/\.md$/i, '')}</h3>
                <p className="mt-1 truncate text-meta text-ink-3" title={active.path}>{active.path}</p>
                {chapterForActive ? (
                  <div className="mt-2 flex items-center gap-1" data-testid="chapter-neighbours">
                    <button
                      type="button"
                      className="rounded-control px-2 py-1 text-meta text-ink-2 hover:bg-hover disabled:opacity-40"
                      disabled={!chapterNeighbours.previous}
                      onClick={() => {
                        const target = chapterNeighbours.previous;
                        if (target) void openByPath(target.path);
                      }}
                    >
                      上一章
                    </button>
                    <button
                      type="button"
                      className="rounded-control px-2 py-1 text-meta text-ink-2 hover:bg-hover disabled:opacity-40"
                      disabled={!chapterNeighbours.next}
                      onClick={() => {
                        const target = chapterNeighbours.next;
                        if (target) void openByPath(target.path);
                      }}
                    >
                      下一章
                    </button>
                    <span aria-hidden className="mx-1 h-4 w-px bg-line" />
                    {targetEditing ? (
                      <span className="flex items-center gap-1">
                        <input
                          aria-label="本章字数目标"
                          type="number"
                          min={0}
                          step={100}
                          value={targetDraft}
                          autoFocus
                          onChange={(event) => setTargetDraft(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              const parsed = Number(targetDraft);
                              void saveTarget(Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : null);
                            }
                            if (event.key === 'Escape') setTargetEditing(false);
                          }}
                          className="h-7 w-24 rounded-control border border-line-strong bg-field px-2 text-meta text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        />
                        <button type="button" className="rounded-control px-2 py-1 text-meta text-accent-ink hover:bg-hover" onClick={() => {
                          const parsed = Number(targetDraft);
                          void saveTarget(Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : null);
                        }}>保存</button>
                        <button type="button" className="rounded-control px-1 py-1 text-meta text-ink-3 hover:bg-hover" onClick={() => { setTargetDraft(''); void saveTarget(null); }}>清除</button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        data-testid="chapter-word-target"
                        className="rounded-control px-2 py-1 text-meta text-ink-2 hover:bg-hover"
                        title="本章字数目标只影响这一章的进度显示"
                        onClick={() => {
                          setTargetDraft(chapterTarget === null ? '' : String(chapterTarget));
                          setTargetEditing(true);
                        }}
                      >
                        {chapterTarget === null
                          ? '设本章目标'
                          : `本章目标 ${chapterTarget.toLocaleString('zh-CN')} 字（${Math.min(100, Math.round((stats.words / chapterTarget) * 100))}%）`}
                      </button>
                    )}
                  </div>
                ) : null}
                {hasContract ? (
                  <details className="mt-2 rounded-control bg-inset px-2 py-1.5" data-testid="chapter-contract">
                    <summary className="cursor-pointer text-meta text-ink-2">
                      本章契约
                      {activeContract.goals.length > 0 ? ` · ${activeContract.goals.length} 条目标` : ''}
                      {activeContract.notes ? ' · 有作者备注' : ''}
                    </summary>
                    {activeContract.goals.length > 0 ? (
                      <ul className="mt-2 list-disc space-y-1 pl-4 text-meta text-ink-2">
                        {activeContract.goals.map((goal) => (
                          <li key={goal.id}>{goal.text}</li>
                        ))}
                      </ul>
                    ) : null}
                    {activeContract.notes ? (
                      <p className="mt-2 whitespace-pre-wrap text-meta text-ink-3">{activeContract.notes}</p>
                    ) : null}
                  </details>
                ) : null}
                </div>
              </header>
              {preview ? (
                <div className="flex min-h-0 flex-1 flex-col p-3">
                  <MarkdownPreview
                    manuscript
                    source={active.draft}
                    currentPath={active.path}
                    projectId={projectId}
                    onOpenDocument={(path) => {
                      // Following a link out of a preview means "open that document", so the
                      // author lands back on the editing surface, not on another preview.
                      setPreview(false);
                      void openByPath(path);
                    }}
                    onOpenAttachment={(path) => {
                      window.open(mediaUrl(projectId, path), '_blank', 'noopener');
                    }}
                    onBlocked={(reason) => setFeedback({ tone: 'warn', text: `该链接已被拦截：${reason}` })}
                  />
                </div>
              ) : (
                <div className="flex min-h-0 flex-1">
                  {outlineOpen && outlineEntries.length > 0 ? (
                    <nav
                      aria-label="文档大纲"
                      className="w-52 shrink-0 overflow-y-auto border-r border-line-soft py-2 pl-2 pr-1"
                      data-testid="document-outline"
                    >
                      <ul className="flex flex-col">
                        {outlineEntries.map((entry, index) => (
                          <li key={`${entry.from}-${entry.level}`}>
                            <button
                              type="button"
                              onClick={() => jumpToHeading(entry.from)}
                              aria-current={index === activeOutlineIndex ? 'location' : undefined}
                              data-level={entry.level}
                              className={cn(
                                'block w-full truncate rounded-control py-1 pr-2 text-left text-ui transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                                index === activeOutlineIndex ? 'bg-accent-tint text-accent-ink' : 'text-ink-2',
                              )}
                              style={{ paddingLeft: `${(entry.level - 1) * 12 + 8}px` }}
                              title={entry.text}
                            >
                              {entry.text || '（未命名标题）'}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </nav>
                  ) : null}
                  <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                  <Suspense fallback={(
                    <div
                      role="status"
                      aria-label="正文编辑器加载中"
                      aria-busy="true"
                      className="flex min-h-0 flex-1 items-center justify-center text-ui text-ink-3"
                    >
                      正在加载正文编辑器…
                    </div>
                  )}>
                    <InitialMarkdownEditor
                      readingPreferences={readingPreferences}
                      documentId={active.documentId}
                      showLineNumbers={showLineNumbers}
                      value={active.draft}
                      scrollTop={active.scrollTop}
                      onChange={(value, edit) => updateDraft(active.documentId, value, edit)}
                      onSelect={(selection) => setSelection(active.documentId, selection)}
                      onScrollTop={(scrollTop) => setScrollTop(active.documentId, scrollTop)}
                      onSave={() => void saveNow()}
                      selectionRequest={editorSelectionRequest && {
                        start: editorSelectionRequest.start,
                        end: editorSelectionRequest.end,
                        token: editorSelectionRequest.token,
                      }}
                      onSelectionRequestHandled={(token) =>
                        useDocumentsStore.getState().clearEditorSelectionRequest(active.documentId, token)
                      }
                      editRequest={
                        editorEditRequest?.documentId === active.documentId ? editorEditRequest : null
                      }
                      onEditRequestHandled={(token, outcome) => {
                        useDocumentsStore.getState().clearEditorEditRequest(active.documentId, token);
                        if (outcome === 'conflict') {
                          setFeedback({
                            tone: 'warn',
                            text: '规则补写没能自动合入当前正文；你的草稿保持不变',
                          });
                        }
                      }}
                    />
                  </Suspense>
                  </div>
                </div>
              )}
              <p className="mx-4 flex min-h-8 shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-line py-2 font-mono text-meta text-ink-3" role="status">
                <span>{savePhaseText(active.dirty, saveState)}</span>
                <span>·</span>
                <span>{stats.words} 词 / {stats.characters} 字</span>
                <span>·</span>
                <span data-testid="dock-today-progress" title="按字数净增量累计；只记在本机">
                  今日 {writingProgress.today.toLocaleString('zh-CN')} 字
                  {writingProgress.streak > 1 ? ` · 连续 ${writingProgress.streak} 天` : ''}
                </span>
                <span>·</span>
                <span data-testid="dock-project-progress">
                  {projectProgress.kind === 'loading'
                    ? '全书字数读取中…'
                    : projectProgress.kind === 'failed'
                      ? '全书字数读不到'
                      : projectProgress.target
                        ? `全书 ${projectProgress.words.toLocaleString('zh-CN')} 字 / 目标 ${projectProgress.target.toLocaleString('zh-CN')} 字（${Math.round((projectProgress.words / projectProgress.target) * 100)}%）`
                        : `全书 ${projectProgress.words.toLocaleString('zh-CN')} 字`}
                </span>
                {active.selection && active.selection.end > active.selection.start ? <span>· 选中 {active.selection.end - active.selection.start} 字</span> : null}
                {feedback && (
                  <span
                    className={cn(
                      'ml-auto',
                      feedback.tone === 'ok' && 'text-green',
                      feedback.tone === 'warn' && 'text-orange',
                      feedback.tone === 'error' && 'text-red',
                    )}
                  >
                    {feedback.text}
                  </span>
                )}
              </p>
            </>
          ) : (
            <WorkspaceEmptyState
              label="文稿起步提示"
              title="从一份文稿开始"
              icon={<Page className="size-8" />}
              description={treeCollapsed
                ? '打开目录选择文稿，或用「＋」新建。'
                : '从左侧目录打开，或用「＋」新建。'}
              action={treeCollapsed ? { label: '浏览文稿目录', onClick: () => setTreeCollapsed(false) } : undefined}
            />
          )}
        </div>
      </div>
    </section>
  );

  /** A preview link names a path; the tree row for it carries the document id. */
  function openByPath(path: string) {
    const entry = useTreeStore.getState().findEntry(path);
    if (!entry || entry.kind !== 'document' || !entry.documentId) {
      setFeedback({ tone: 'warn', text: `项目里找不到 ${path}` });
      return;
    }
    return openFromTree({ documentId: entry.documentId, path });
  }
}

/** The save machine's phase, in the author's words rather than a spinner colour. */
export function savePhaseText(
  dirty: boolean,
  state: { phase: string; attempt: number; savedAt: string | null } | undefined,
): string {
  if (state?.phase === 'saving') return '保存中';
  if (state?.phase === 'retrying') return `断线重试中（第 ${state.attempt} 次）`;
  if (state?.phase === 'unknown') return '上次保存结果未知';
  if (state?.phase === 'blocked') return '暂不可写';
  if (dirty) return '未保存';
  if (state?.phase === 'idle' && state.savedAt) {
    const at = new Date(state.savedAt);
    if (!Number.isNaN(at.getTime())) return `已保存 ${at.toLocaleTimeString('zh-CN', { hour12: false })}`;
  }
  return '已同步';
}

function RecoveryPrompt({
  prompt,
  onAccept,
  onDismiss,
}: {
  prompt: { documentId: string; draft: string; savedAt: string };
  onAccept: () => void;
  onDismiss: () => void;
}) {
  const when = new Date(prompt.savedAt);
  return (
    <div
      role="alertdialog"
      aria-label="本机草稿恢复"
      className="flex flex-wrap items-center gap-2 rounded-control bg-inset px-3 py-2 text-ui"
    >
      <span>
        本机还有一份 {Number.isFinite(when.getTime()) ? when.toLocaleString('zh-CN') : '更早'} 保存的未提交草稿，
        而服务器版本已经变化。要先看本机版本吗？
      </span>
      <span className="ml-auto flex items-center gap-1">
        <HeroButton variant="tertiary" size="sm" onPress={onAccept}>
          用本机草稿
        </HeroButton>
        <HeroButton variant="tertiary" size="sm" onPress={onDismiss}>
          保留服务器版本
        </HeroButton>
      </span>
    </div>
  );
}

function DocumentTabs({
  documents,
  activeDocumentId,
  onSelect,
  onClose,
  titles,
}: {
  titles: Record<string, { title: string }>;
  documents: DocumentDraft[];
  activeDocumentId: string | null;
  onSelect: (documentId: string) => void;
  onClose: (documentId: string) => void;
}) {
  if (documents.length === 0) return null;
  return (
    <ul className="flex min-h-8 shrink-0 flex-nowrap gap-1 overflow-x-auto" aria-label="已打开文档">
      {documents.map((document) => {
        const selected = document.documentId === activeDocumentId;
        const label = titles[document.path]?.title || document.path.split('/').pop()?.replace(/\.md$/i, '') || document.path;
        return (
          <li key={document.documentId} className="min-w-0 shrink-0">
            <span
              className={cn(
                'inline-flex min-h-9 max-w-[240px] items-center gap-1 rounded-control py-1 pr-1 pl-2 text-ui',
                selected ? 'bg-surface text-ink shadow-card' : 'text-ink-2 hover:bg-hover',
              )}
            >
              <HeroButton
                type="button"
                size="sm"
                variant="ghost"
                aria-pressed={selected}
                aria-label={`${label}（${document.path}）`}
                onPress={() => onSelect(document.documentId)}
                className="min-w-0! justify-start! truncate! p-0! text-ui!"
              >
                <span className="truncate" title={document.path}>{label}</span>
              </HeroButton>
              {document.dirty && (
                // Dirty reads as text too, not only as a dot or colour.
                <span aria-label="有未保存修改" className="shrink-0 text-orange">
                  ●
                </span>
              )}
              <HeroButton
                type="button"
                size="sm"
                variant="ghost"
                onPress={() => onClose(document.documentId)}
                aria-label={`关闭 ${document.path}`}
                className="size-11! sm:size-8! min-w-0! shrink-0 rounded-control! p-0! text-ui! hover:bg-hover-2"
              >
                ×
              </HeroButton>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
