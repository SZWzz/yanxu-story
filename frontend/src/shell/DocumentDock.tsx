import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';

import { forgetEditorState } from '../components/editor/editorStateCache';
import { MarkdownPreview } from '../components/editor/MarkdownPreview';
import { MarkdownFormatToolbar } from '../components/editor/MarkdownFormatToolbar';
import { EditorPaneSplitView, EditorViewModeToggle, type EditorViewMode } from '../components/editor/EditorPaneSplitView';
import type { MarkdownFormatAction } from '../components/editor/markdownFormatting';
import { ReadingPreferences } from '../components/editor/ReadingPreferences';
import { activeHeadingIndex, parseHeadingsFromText } from '../components/editor/editorDecorations';
import { dayKey, progressOf, readWritingStats, recordWords, writeWritingStats, type WritingProgress, type WritingStats } from '../domain/writingStats';
import { compareNaturalNames } from '../domain/tree';
import { promoteDraftToChapter } from '../services/chapterPromote';
import { DocumentStartGuide, type DockStartSection } from './DocumentStartGuide';
export type { DockStartSection };
import { DirtyTabCloseDialog } from './DirtyTabCloseDialog';
import { NoteShareDialog } from '../components/editor/NoteShareDialog';
import { RecoverableDraftsBanner, RecoveryPromptBanner } from './RecoveryPromptBanner';
import { useWritingPreferences } from '../state/writingPreferences';
import { RemoteChange } from '../components/editor/RemoteChange';
import { DocumentTree } from '../components/tree/DocumentTree';
import { Button as HeroButton, ToggleButton } from '@heroui/react';
import { ArrowLeft, Check, Collapse, Compass, Expand, ExpandLines, FloppyDisk, LayoutLeft, LayoutRight, List, MoreHoriz, NavArrowDown, NavArrowLeft, NavArrowRight, Page, SidebarCollapse, SidebarExpand, Xmark } from 'iconoir-react';
import { WorkspaceEmptyState } from '../components/ui/WorkspaceEmptyState';
import { mediaUrl } from '../domain/preview';
import { shouldOverlayDockTree } from '../domain/layout';
import { handleFocusTrapKey } from '../lib/focusTrap';
import { textStats } from '../domain/markdown';
import { draftRecoveryDecision } from '../domain/recovery';
import { useDocumentsStore, type DocumentDraft } from '../state/documents';
import { useQuotedPassagesStore } from '../state/quotedPassages';
import { recoveryStore } from '../services/recovery';
import { readDocument } from '../services/documents';
import { fetchChapterWordTarget, saveChapterWordTarget } from '../services/story';
import { useProjectWordCount } from './useProjectWordCount';
import { useOpenPathRequest } from './useOpenRequest';
import { useTreeStore } from '../state/tree';
import { ChapterStatusAction } from '../features/chapters/ChapterStatusAction';
import { ChapterPrewriteChecklistDrawer } from '../features/writing/ChapterPrewriteChecklistDrawer';
import { ChapterContractSummarySection } from '../features/chapters/ChapterSummaryCard';
import type { DockSection, DockView } from './DockedSectionPanel';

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
  summary: string;
} {
  if (!contract) return { goals: [], notes: '', summary: '' };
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
  return {
    goals,
    notes: typeof contract.author_notes === 'string' ? contract.author_notes.trim() : '',
    summary: typeof contract.summary === 'string' ? contract.summary.trim() : '',
  };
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
import { useDraftRecovery, useRecoverableDrafts, useRecoveryCleanup } from './useDraftRecovery';
import { useChapterByPath } from './useChapterByPath';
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
  onOpenStoryTarget,
  onOpenDockSection,
  showStartPage = false,
  startTabOpen = showStartPage,
  documentsTabOpen = !showStartPage,
  onOpenDocumentsWorkspace,
  dockPanels = [],
  dockView = 'documents',
  onSelectDockView,
  onSelectDocumentsTab,
  onShowStartPage,
  onCloseDocumentsTab,
  onCloseDockPanel,
  onPopOutDockPanel,
  dockSectionLabelOf,
  showDocumentsContent = true,
}: {
  /** 「开始」页里的“在右侧打开”入口：把对应页面停靠进右侧坞。 */
  onOpenDockSection?: (section: DockStartSection, face?: 'threads' | 'entities') => void;
  /** 右侧顶部按钮打开的是「开始」页；左侧导航/文稿入口打开的是原本文稿工作区。 */
  showStartPage?: boolean;
  /** 开始标签是否已打开；默认跟随 showStartPage。 */
  startTabOpen?: boolean;
  /** 文稿标签是否已打开；默认在非开始页时打开。 */
  documentsTabOpen?: boolean;
  /** 开始页的「文稿」入口：切回原本文稿工作区。 */
  onOpenDocumentsWorkspace?: () => void;
  /** 右侧坞里已停靠的分区页面；与文稿共用同一条顶层标签栏。 */
  dockPanels?: readonly DockSection[];
  dockView?: DockView;
  onSelectDockView?: (view: DockView) => void;
  /** 点击顶层「文稿」标签：切回原本文稿工作区。 */
  onSelectDocumentsTab?: () => void;
  onShowStartPage?: () => void;
  /** 关闭顶层「文稿」标签：只移除这个标签，不收起整个右侧 Dock。 */
  onCloseDocumentsTab?: () => void;
  onCloseDockPanel?: (section: DockSection) => void;
  onPopOutDockPanel?: (section: DockSection) => void;
  dockSectionLabelOf?: (section: DockSection) => string;
  /** 分区页面激活时，文稿 Dock 只保留顶层标签栏，不渲染文稿内容。 */
  showDocumentsContent?: boolean;
  onQuickOpen?: () => void;
  onOpenStoryTarget?: (target: 'threads' | 'entities') => void;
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
  const conflictsById = useDocumentsStore((state) => state.conflictsById);
  const conflictFor = useDocumentsStore((state) => state.conflictFor);
  const saveStates = useDocumentsStore((state) => state.saveStates);
  // The promotion the save executor settled for this document, if any. Passing it down is
  // what turns "the store knows" into "the editor actually applied it".
  const editorEditRequest = useDocumentsStore((state) =>
    activeDocumentId ? state.editorEditRequests[activeDocumentId] ?? null : null,
  );
  const [viewMode, setViewMode] = useState<EditorViewMode>('edit');
  const [editorNarrow, setEditorNarrow] = useState(false);
  const [formatRequest, setFormatRequest] = useState<{ action: MarkdownFormatAction; token: number } | null>(null);
  const [showLineNumbers, setShowLineNumbers] = useState(false);
  /** 文档内大纲：长章里"跳到第二节"是最高频的动作，默认收起以免挤占正文。 */
  const [outlineOpen, setOutlineOpen] = useState(false);
  /** 本章字数目标（服务端按章存；读不到就当没设）。 */
  const [chapterTarget, setChapterTarget] = useState<number | null>(null);
  const [targetDraft, setTargetDraft] = useState('');
  const [targetEditing, setTargetEditing] = useState(false);
  /** 今日字数与连续天数：本机统计，按字数净增量累计。 */
  const statsRef = useRef<WritingStats | null>(null);
  if (!statsRef.current) statsRef.current = readWritingStats();
  const [writingProgress, setWritingProgress] = useState<WritingProgress>(() => progressOf(statsRef.current!));
  const [pendingCloseId, setPendingCloseId] = useState<string | null>(null);
  const [closingSaveBusy, setClosingSaveBusy] = useState(false);
  const [promoting, setPromoting] = useState(false);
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
   * 通过 `useChapterByPath` 订阅 `chapterReadVersions`，自动保存后刷新 `savedRevisionId`。
   */
  const [chapterStatusEpoch, setChapterStatusEpoch] = useState(0);
  const chapterMenu = useRef<HTMLDetailsElement>(null);
  const [shareOpen, setShareOpen] = useState(false);
  const toggleFocus = useCallback(() => {
    if (chapterMenu.current) chapterMenu.current.open = false;
    onToggleFocus?.();
    requestAnimationFrame(() => dockRef.current?.querySelector<HTMLElement>('.cm-content')?.focus());
  }, [onToggleFocus]);
  const onStartPage = showDocumentsContent && showStartPage;
  useEffect(() => {
    if (!focused || onStartPage) return;
    const exit = (event: KeyboardEvent) => {
      const overlay = Array.from(document.querySelectorAll('[role="dialog"], [role="alertdialog"], dialog[open], .cm-search')).some(node => !node.closest('[hidden], [inert]') && getComputedStyle(node).display !== 'none');
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || chapterMenu.current?.open || overlay) return;
      event.preventDefault();
      event.stopPropagation();
      toggleFocus();
    };
    window.addEventListener('keydown', exit, true);
    return () => window.removeEventListener('keydown', exit, true);
  }, [focused, onStartPage, toggleFocus]);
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
  const treeOverlayOpen = narrow && !treeCollapsed && !focused && !onStartPage;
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
  const { chapterByPath, setChapterByPath } = useChapterByPath({
    projectId,
    enabled: wantsChapterActions,
    epoch: chapterStatusEpoch,
  });
  const chapterForActive = active ? chapterByPath[active.path] ?? null : null;
  const activeContract = useMemo(
    () => chapterContractOf(chapterForActive?.contract),
    [chapterForActive?.contract],
  );
  const hasContract = activeContract.goals.length > 0 || Boolean(activeContract.notes) || Boolean(activeContract.summary);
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
  const projectProgress = useProjectWordCount(projectId, scopedDocuments);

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
    const ordered = Object.values(chapterByPath).sort((left, right) => {
      if (typeof left.orderIndex === 'number' && typeof right.orderIndex === 'number' && left.orderIndex !== right.orderIndex) {
        return left.orderIndex - right.orderIndex;
      }
      return compareNaturalNames(left.path, right.path);
    });
    const index = ordered.findIndex((row) => row.id === chapterForActive.id);
    if (index < 0) return { previous: null, next: null };
    return {
      previous: index > 0 ? ordered[index - 1] : null,
      next: index < ordered.length - 1 ? ordered[index + 1] : null,
    };
  }, [chapterByPath, chapterForActive]);
  const dockSideHint = dockSideLockedReason
    ?? `现在在${dockSide === 'left' ? '左' : '右'}边；按一下换到另一边。`;

  const openDocumentIds = useMemo(() => new Set(scopedDocuments.map((doc) => doc.documentId)), [scopedDocuments]);
  useDraftRecovery(projectId, scopedDocuments);
  useRecoveryCleanup();
  const recoverable = useRecoverableDrafts(projectId, openDocumentIds);
  const recheckRemote = useRemoteWatch({ projectId });
  // Paused while a conflict is on screen: the author decides, not the timer.
  // On HTTP 409, pull remote version immediately instead of waiting 20s for polling.
  useAutosave({
    projectId,
    delayMs: autosaveDelayMs,
    enabled: !scopedDocuments.some((document) => Boolean(conflictsById[document.documentId]) || document.documentId === conflictFor),
    onConflict: () => { void recheckRemote(); },
  });

  const hasUnsavedWork = scopedDocuments.some((document) => {
    const phase = saveStates[document.documentId]?.phase;
    return document.dirty || phase === 'saving' || phase === 'retrying';
  });
  useEffect(() => {
    if (!hasUnsavedWork) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [hasUnsavedWork]);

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
      targetLine?: number,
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
          truncated: result.truncated,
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
        if (targetLine !== undefined && requestToken !== undefined) {
          useDocumentsStore.getState().requestEditorSelection(
            entry.documentId,
            { start: 0, end: 0, line: targetLine },
            requestToken,
          );
        } else if (evidence && requestToken !== undefined) {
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
      if (request.selection || request.line !== undefined) setViewMode('edit');
      return openFromTree(entry, request.selection, request.token, request.line);
    },
    onMissing: (path) => setFeedback({ tone: 'warn', text: `项目里找不到 ${path}` }),
  });

  const saveNow = useCallback(async () => {
    const draft = useDocumentsStore.getDraft(activeDocumentId ?? '');
    if (!draft) return;
    if (draft.truncated) {
      setFeedback({ tone: 'warn', text: '此文稿超过 2MB 已截断，当前为只读状态，无法保存' });
      return;
    }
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

  const finalizeClose = (documentId: string, discard: boolean) => {
    requestClose(documentId, { discard });
    forgetEditorState(documentId);
    recoverable.removeRecord(documentId);
    void recoveryStore.remove(projectId, documentId).catch(() => {});
    setPendingCloseId(null);
  };

  const closeDocument = (documentId: string) => {
    const outcome = requestClose(documentId);
    if (outcome === 'needs-confirmation') {
      setPendingCloseId(documentId);
      return;
    }
    forgetEditorState(documentId);
    recoverable.removeRecord(documentId);
    void recoveryStore.remove(projectId, documentId).catch(() => {});
  };

  const promoteActive = useCallback(async () => {
    if (!active || promoting) return;
    setPromoting(true);
    const title = active.path.split('/').pop()?.replace(/\.md$/i, '') || active.path;
    const result = await promoteDraftToChapter(projectId, active.path, title);
    setPromoting(false);
    if (result.kind !== 'ok') {
      setFeedback({ tone: 'error', text: result.kind === 'unauthorized' ? '需要登录后才能设为章节' : `设为故事章节失败：${result.kind === 'refused' ? result.message : result.detail}` });
      return;
    }
    const row = result.chapter;
    setChapterByPath((prev) => ({
      ...prev,
      [row.note_path]: {
        id: row.id,
        title: row.title || row.note_path,
        status: row.status ?? 'drafting',
        savedRevisionId: row.current_revision_id ?? null,
        contract: row.contract ?? {},
        path: row.note_path,
      },
    }));
    setChapterStatusEpoch((value) => value + 1);
    setFeedback({ tone: 'ok', text: '已设为故事章节，章节目标与审阅功能已解锁' });
  }, [active, projectId, promoting, setChapterByPath]);

  const stats = useMemo(() => textStats(active?.draft ?? ''), [active?.draft]);
  const selectedStats = useMemo(() => {
    if (!active?.selection || active.selection.end <= active.selection.start) return null;
    return textStats(active.draft.slice(active.selection.start, active.selection.end));
  }, [active?.draft, active?.selection?.start, active?.selection?.end]);
  const buildQuotedPassage = useCallback((documentId: string, range: { start: number; end: number }) => {
    const draft = useDocumentsStore.getDraft(documentId);
    if (!draft || range.end <= range.start) return null;
    const text = draft.draft.slice(range.start, range.end);
    if (!text.trim()) return null;
    return {
      documentId: draft.documentId,
      path: draft.path,
      fingerprint: draft.baseFingerprint,
      dirty: draft.dirty,
      start: range.start,
      end: range.end,
      text,
      characters: textStats(text).characters,
    };
  }, []);
  const handleQuoteSelection = useCallback((range: { start: number; end: number }) => {
    if (!active) return;
    const passage = buildQuotedPassage(active.documentId, range);
    if (!passage) return;
    const result = useQuotedPassagesStore.getState().addPassage(passage);
    if (!result.added && result.reason === 'limit') {
      setFeedback({ tone: 'warn', text: '单次最多引用 12 段文稿。' });
    }
  }, [active, buildQuotedPassage]);
  const handleRewriteSelection = useCallback((range: { start: number; end: number }) => {
    if (!active) return;
    const passage = buildQuotedPassage(active.documentId, range);
    if (!passage) return;
    useQuotedPassagesStore.getState().quoteForRewrite(passage);
  }, [active, buildQuotedPassage]);
  const activeTitle = active
    ? chapterForActive?.title || active.path.split('/').pop()?.replace(/\.md$/i, '') || active.path
    : '';
  const saveNeedsAttention = saveState?.phase === 'unknown' || saveState?.phase === 'blocked' || saveState?.phase === 'retrying';
  const canManualSave = Boolean(active && !active.truncated && (active.dirty || saveNeedsAttention));

  /**
   * 今日字数：只在"当前文稿的字数"变化时记一笔。基线保存在会话 ref 中，
   * 所以切章不会把上一章的字算进来，删字也不会从今天扣（口径写在 `domain/writingStats`）。
   */
  useEffect(() => {
    if (!activeDocumentId) return;
    const previous = statsRef.current ?? readWritingStats();
    const today = dayKey(Date.now());
    const hadToday = Boolean(previous.days[today]);
    const prevTodayWords = previous.days[today]?.words ?? 0;
    const recorded = recordWords(previous, activeDocumentId, stats.words);
    statsRef.current = recorded.stats;
    if (recorded.progress.today > prevTodayWords || (!hadToday && recorded.stats.days[today])) {
      writeWritingStats(recorded.stats);
    }
    setWritingProgress((current) =>
      recorded.progress.today === current.today && recorded.progress.streak === current.streak
        ? current
        : recorded.progress,
    );
  }, [activeDocumentId, stats.words]);
  const dockStyle = { '--manuscript-size': `${readingPreferences.fontSize}px`, '--manuscript-leading': readingPreferences.lineHeight, '--reading-max': `${readingPreferences.width}px` } as CSSProperties;
  const dockTabs = (
    <DocumentDockTabs
      documents={scopedDocuments}
      titles={chapterByPath}
      activeDocumentId={activeDocumentId}
      startPageActive={onStartPage}
      startTabOpen={startTabOpen}
      documentsTabOpen={documentsTabOpen}
      dockPanels={dockPanels}
      dockView={dockView}
      onSelectDockView={onSelectDockView}
      onSelectDocumentsTab={onSelectDocumentsTab}
      onShowStartPage={onShowStartPage}
      onCloseDocumentsTab={onCloseDocumentsTab ?? onClose}
      onCloseDockPanel={onCloseDockPanel}
      onPopOutDockPanel={onPopOutDockPanel}
      dockSectionLabelOf={dockSectionLabelOf}
      maximized={maximized}
      onSelect={setActive}
      onClose={closeDocument}
      onCloseWorkspace={onClose}
      onToggleMaximize={onToggleMaximize}
      dockSide={dockSide}
      onToggleDockSide={onToggleDockSide}
      dockSideHint={dockSideHint}
      dockSideLockedReason={dockSideLockedReason}
    />
  );

  if (!showDocumentsContent) {
    return (
      <section
        id="document-panel"
        ref={dockRef}
        aria-label="文稿工作区"
        data-focus-mode="false"
        style={dockStyle}
        className="@container relative flex min-h-0 min-w-0 shrink-0 flex-col overflow-hidden border-l border-line bg-page text-ink"
      >
        {!focused ? dockTabs : null}
      </section>
    );
  }

  // 右侧顶部按钮在无文稿时打开顶层「开始」页；左侧导航/文稿入口
  // 仍走下面的原本文稿工作区（页头、工具条、目录树、纸张卡片）。
  if (onStartPage) {
    return (
      <section
        id="document-panel"
        ref={dockRef}
        aria-label="文稿工作区"
        data-focus-mode="false"
        style={dockStyle}
        className="@container relative flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-l border-line bg-page text-ink"
      >
        {dockTabs}
        <DocumentStartGuide
          onOpenDocumentsWorkspace={onOpenDocumentsWorkspace}
          onSearch={onQuickOpen}
          onOpenStoryTarget={onOpenStoryTarget}
          onOpenDockSection={onOpenDockSection}
        />
      </section>
    );
  }

  return (
    <section
      id="document-panel"
      ref={dockRef}
      aria-label="文稿工作区"
      data-focus-mode={focused ? 'true' : 'false'}
      style={dockStyle}
      className="@container relative flex h-full min-h-0 min-w-0 flex-col overflow-hidden border-l border-line bg-page text-ink"
    >
      {!focused ? dockTabs : null}
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden p-3 md:p-4">
      <header className="flex min-h-9 shrink-0 flex-wrap items-center gap-2 border-b border-line-soft pb-2">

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
        {focused ? (
          <h2 className="min-w-0 truncate text-ui font-medium text-ink-2" title={active ? activeTitle : undefined}>
            {active ? activeTitle : '文稿'}
          </h2>
        ) : null}
        {focused ? <span className="shrink-0 text-meta text-ink-3">专注</span> : null}
        {onReturnWriting ? <HeroButton variant="ghost" size="sm" onPress={onReturnWriting} aria-label="返回写作文稿" className="min-h-11! text-ui! sm:min-h-8!">返回写作</HeroButton> : null}
        <div role="group" aria-label="文稿操作" className="ml-auto flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
          {focused ? (
            <>
              <span
                role="status"
                data-testid="focus-save-status"
                className="flex items-center gap-2 font-mono text-meta text-ink-3"
              >
                <span>{active ? savePhaseText(active.dirty, saveState) : '未打开文稿'}</span>
                {feedback ? (
                  <span
                    className={cn(
                      feedback.tone === 'ok' && 'text-green',
                      feedback.tone === 'warn' && 'text-orange',
                      feedback.tone === 'error' && 'text-red',
                    )}
                  >
                    {feedback.text}
                  </span>
                ) : null}
              </span>
              <span className="inline-flex" title="退出专注写作（Esc）">
                <HeroButton
                  className={cn(toolbarActionClass, 'border border-line bg-field text-ink-2 hover:bg-hover')}
                  variant="ghost"
                  size="sm"
                  aria-label="退出专注"
                  onPress={toggleFocus}
                >
                  <Collapse className="size-4 shrink-0" aria-hidden />
                  <span>退出专注</span>
                </HeroButton>
              </span>
            </>
          ) : (
            <>
              <div className="flex items-center gap-2">
                <EditorViewModeToggle
                  mode={viewMode}
                  disabled={!active}
                  narrow={editorNarrow}
                  onChange={setViewMode}
                />
                {/* 自动保存一直开着（底部状态栏写着「已同步」/「保存中」）。这一颗是手动
                    兜底，已同步且无异常状态时弱化并禁用，避免给人一种"不点就不存"的错觉。 */}
                <span
                  className="inline-flex"
                  title={
                    !active
                      ? '未打开文稿'
                      : saveNeedsAttention
                        ? '当前保存状态需要确认'
                        : active.dirty
                          ? '手动保存当前修改（⌘/Ctrl+S）'
                          : '已同步；自动保存已开启'
                  }
                >
                  <HeroButton
                    className={cn(toolbarActionClass, !canManualSave && 'text-ink-3! opacity-60!')}
                    variant="tertiary"
                    size="sm"
                    onPress={() => void saveNow()}
                    isDisabled={!canManualSave}
                  >
                    <FloppyDisk className="size-4 shrink-0" aria-hidden /><span>保存</span>
                  </HeroButton>
                </span>
              </div>
              <div role="group" aria-label="文稿布局" className="flex items-center gap-1 border-l border-line pl-2">
                {/* 窄屏工具条只有一行，放不下大纲和专注；那里改从「文稿更多选项」里开。 */}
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
                {onToggleFocus ? (
                  <span className="hidden sm:inline-flex" title="专注写作（仅保留正文、保存状态与退出）">
                    <ToggleButton
                      variant="ghost"
                      size="sm"
                      className={cn(toolbarActionClass, 'text-ink-2! hover:bg-hover')}
                      aria-label="专注写作"
                      isSelected={false}
                      isDisabled={!active}
                      onChange={toggleFocus}
                    >
                      <ExpandLines className="size-4 shrink-0" aria-hidden />
                      <span>专注</span>
                    </ToggleButton>
                  </span>
                ) : null}
              </div>
            </>
          )}
          <div className="flex items-center gap-1">
          <details ref={chapterMenu} className="relative" onKeyDown={(event) => {
            if (event.key === 'Escape') { event.currentTarget.open = false; event.currentTarget.querySelector('summary')?.focus(); event.stopPropagation(); }
          }}>
            <summary role="button" aria-label="文稿更多选项" title="文稿更多选项" className="flex size-11 sm:size-8 cursor-pointer list-none items-center justify-center rounded-control text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden"><MoreHoriz className="size-4" aria-hidden /></summary>
            <div className="absolute top-full right-0 z-30 mt-2 flex max-h-[calc(100dvh-160px)] w-64 max-w-[calc(100vw-80px)] flex-col items-stretch gap-1 overflow-y-auto overscroll-contain rounded-card bg-surface p-2 shadow-overlay [&>button]:h-auto [&>button]:min-h-11 [&>button]:w-full [&>button]:justify-start [&>button]:whitespace-normal [&>button]:py-2">
          <p className="px-2 text-meta text-ink-3">阅读与布局</p>
          {onQuickOpen ? <HeroButton variant="ghost" size="sm" onPress={() => { if (chapterMenu.current) chapterMenu.current.open = false; onQuickOpen(); }} className="flex! min-h-11! w-full! justify-start! px-2! text-ui!">搜索与跳转</HeroButton> : null}
          {onToggleFocus ? <HeroButton variant="ghost" size="sm" isDisabled={!active} onPress={toggleFocus} className="flex! sm:hidden! min-h-11! w-full! justify-start! px-2! text-ui!">{focused ? '退出专注写作' : '专注写作'}</HeroButton> : null}
          <ToggleButton
            variant="ghost"
            size="sm"
            isSelected={outlineOpen}
            isDisabled={!active || outlineEntries.length === 0}
            onChange={() => { setOutlineOpen((open) => !open); if (chapterMenu.current) chapterMenu.current.open = false; }}
            className="flex! min-h-11! w-full! items-center! justify-start! gap-2! rounded-control! px-2! text-ui! font-normal!"
          >
            <span aria-hidden className="inline-flex size-4 shrink-0 items-center justify-center rounded-chip border border-line-strong text-accent-ink">{outlineOpen ? <Check className="size-3" strokeWidth={2.5} aria-hidden /> : null}</span><span>文档大纲</span>
          </ToggleButton>
          <ReadingPreferences />
          <ToggleButton variant="ghost" size="sm" isSelected={showLineNumbers} onChange={setShowLineNumbers} className="flex! min-h-11! w-full! items-center! justify-start! gap-2! rounded-control! px-2! text-ui! font-normal!">
            <span aria-hidden className="inline-flex size-4 shrink-0 items-center justify-center rounded-chip border border-line-strong text-accent-ink">{showLineNumbers ? <Check className="size-3" strokeWidth={2.5} aria-hidden /> : null}</span><span>显示行号</span>
          </ToggleButton>
          {active ? (
            <>
              <p className="border-t border-line-soft px-2 pt-2 text-meta text-ink-3">导出与分享</p>
              <HeroButton
                variant="ghost"
                size="sm"
                className="flex! min-h-11! w-full! justify-start! px-2! text-ui!"
                onPress={() => {
                  if (chapterMenu.current) chapterMenu.current.open = false;
                  const encoded = active.path.split('/').map(encodeURIComponent).join('/');
                  window.open(`/api/export/${encoded}?project_id=${encodeURIComponent(projectId)}&download=false`, '_blank', 'noopener,noreferrer');
                }}
              >
                打印 / 导出离线 HTML
              </HeroButton>
              <HeroButton
                variant="ghost"
                size="sm"
                className="flex! min-h-11! w-full! justify-start! px-2! text-ui!"
                onPress={() => {
                  if (chapterMenu.current) chapterMenu.current.open = false;
                  setShareOpen(true);
                }}
              >
                分享此文稿…
              </HeroButton>
            </>
          ) : null}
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
          </div>
        </div>
      </header>

      {shareOpen && active ? (
        <NoteShareDialog
          projectId={projectId}
          notePath={active.path}
          title={activeTitle}
          onClose={() => setShareOpen(false)}
        />
      ) : null}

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

      <RecoverableDraftsBanner
        records={recoverable.records}
        unavailable={recoverable.unavailable}
        onOpenRecord={(record) => {
          void openFromTree({ documentId: record.documentId, path: record.path });
        }}
        onDismissAll={recoverable.dismissAll}
      />

      {recoveryPrompt && scopedDocuments.some(document => document.documentId === recoveryPrompt.documentId) && (
        <RecoveryPromptBanner
          prompt={recoveryPrompt}
          serverContent={
            scopedDocuments.find((doc) => doc.documentId === recoveryPrompt.documentId)?.baseContent ?? null
          }
          onAccept={() => {
            recoverable.removeRecord(recoveryPrompt.documentId);
            useDocumentsStore.getState().acceptRecovery();
          }}
          onDismiss={() => {
            const documentId = recoveryPrompt.documentId;
            recoverable.removeRecord(documentId);
            useDocumentsStore.getState().dismissRecovery();
            void recoveryStore.remove(projectId, documentId).catch(() => {});
          }}
        />
      )}

      {pendingCloseId ? (() => {
        const closingDoc = scopedDocuments.find((doc) => doc.documentId === pendingCloseId);
        if (!closingDoc) return null;
        const closingTitle = chapterByPath[closingDoc.path]?.title || closingDoc.path.split('/').pop()?.replace(/\.md$/i, '') || closingDoc.path;
        return (
          <DirtyTabCloseDialog
            title={closingTitle}
            path={closingDoc.path}
            saving={closingSaveBusy}
            onCancel={() => setPendingCloseId(null)}
            onDiscardAndClose={() => finalizeClose(closingDoc.documentId, true)}
            onSaveAndClose={() => {
              setClosingSaveBusy(true);
              void manualSave(closingDoc.documentId).then((res) => {
                setClosingSaveBusy(false);
                if (res.kind === 'saved' || res.kind === 'no-changes') {
                  finalizeClose(closingDoc.documentId, false);
                } else {
                  setPendingCloseId(null);
                  setFeedback({ tone: 'warn', text: '保存未完成，已保留当前标签与草稿' });
                }
              });
            }}
          />
        );
      })() : null}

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
                ? 'absolute inset-y-0 left-0 z-20 flex min-h-0 w-[min(18rem,85%)] shrink-0 overflow-hidden rounded-card bg-surface shadow-overlay'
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
              {!focused ? (
              <header className="shrink-0 border-b border-line-soft">
                <div className="mx-auto w-full max-w-[var(--reading-max)] px-[clamp(16px,3cqi,40px)] py-3">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="min-w-0 truncate text-title font-semibold tracking-tight text-ink" title={activeTitle}>{activeTitle}</h3>
                    {chapterForActive ? (
                      <div className="flex shrink-0 items-center gap-1" data-testid="chapter-neighbours">
                        <button
                          type="button"
                          className="inline-flex min-h-7 pointer-coarse:min-h-11 items-center gap-1 rounded-control px-2 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink disabled:opacity-35 disabled:hover:bg-transparent"
                          disabled={!chapterNeighbours.previous}
                          onClick={() => {
                            const target = chapterNeighbours.previous;
                            if (target) void openByPath(target.path);
                          }}
                        >
                          <NavArrowLeft className="size-3.5 shrink-0" aria-hidden />
                          <span>上一章</span>
                        </button>
                        <button
                          type="button"
                          className="inline-flex min-h-7 pointer-coarse:min-h-11 items-center gap-1 rounded-control px-2 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink disabled:opacity-35 disabled:hover:bg-transparent"
                          disabled={!chapterNeighbours.next}
                          onClick={() => {
                            const target = chapterNeighbours.next;
                            if (target) void openByPath(target.path);
                          }}
                        >
                          <span>下一章</span>
                          <NavArrowRight className="size-3.5 shrink-0" aria-hidden />
                        </button>
                      </div>
                    ) : wantsChapterActions ? (
                      <button
                        type="button"
                        data-testid="promote-to-chapter"
                        disabled={promoting}
                        title="升级为故事章节后可使用章节目标、摘要、审阅与上一章/下一章"
                        onClick={() => void promoteActive()}
                        className="inline-flex min-h-6 pointer-coarse:min-h-11 shrink-0 items-center rounded-control border border-line bg-field px-2 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink disabled:opacity-50"
                      >
                        {promoting ? '正在设置…' : '设为故事章节'}
                      </button>
                    ) : null}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-ink-3">
                    <p className="max-w-[30ch] truncate" title={active.path}>{active.path}</p>
                    {chapterForActive ? (
                      <>
                        {targetEditing ? (
                          <span className="inline-flex items-center gap-1">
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
                              className="h-6 w-24 rounded-control border border-line-strong bg-field px-2 text-meta text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                            />
                            <button type="button" className="rounded-control px-1.5 py-0.5 text-meta text-accent-ink hover:bg-hover" onClick={() => {
                              const parsed = Number(targetDraft);
                              void saveTarget(Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : null);
                            }}>保存</button>
                            <button type="button" className="rounded-control px-1 py-0.5 text-meta text-ink-3 hover:bg-hover" onClick={() => { setTargetDraft(''); void saveTarget(null); }}>清除</button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            data-testid="chapter-word-target"
                            className="inline-flex min-h-6 pointer-coarse:min-h-11 items-center rounded-control px-1.5 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink"
                            title="本章字数目标只影响这一章的进度显示"
                            onClick={() => {
                              setTargetDraft(chapterTarget === null ? '' : String(chapterTarget));
                              setTargetEditing(true);
                            }}
                          >
                            {chapterTarget === null
                              ? '设本章目标'
                              : `目标 ${chapterTarget.toLocaleString('zh-CN')} 字（${Math.min(100, Math.round((stats.words / chapterTarget) * 100))}%）`}
                          </button>
                        )}
                        <details key="chapter-meta-drawer" className="group open:order-last open:mt-2 open:basis-full open:rounded-control open:border open:border-line-soft open:bg-inset open:px-3 open:py-2.5" data-testid={hasContract ? 'chapter-contract' : 'chapter-summary-drawer'}>
                          <summary className="inline-flex min-h-6 pointer-coarse:min-h-11 cursor-pointer list-none items-center gap-1 rounded-control px-1.5 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink [&::-webkit-details-marker]:hidden">
                            <span>{hasContract ? '本章契约' : chapterForActive.status === 'completed' ? '章节摘要 · 缺摘要' : '章节摘要'}</span>
                            {hasContract ? (
                              <span className="text-ink-3">
                                {[
                                  activeContract.goals.length > 0 ? `${activeContract.goals.length} 条目标` : '',
                                  activeContract.notes ? '有备注' : '',
                                  activeContract.summary ? '有摘要' : chapterForActive.status === 'completed' ? '缺摘要' : '',
                                ].filter(Boolean).join(' · ')}
                              </span>
                            ) : null}
                            <NavArrowDown className="size-3.5 shrink-0 text-ink-3 transition-transform group-open:rotate-180" aria-hidden />
                          </summary>
                          <div className="mt-2 space-y-2 border-t border-line-soft pt-2">
                            {activeContract.goals.length > 0 ? (
                              <ul className="list-disc space-y-1 pl-4 text-meta text-ink-2">
                                {activeContract.goals.map((goal) => (
                                  <li key={goal.id}>{goal.text}</li>
                                ))}
                              </ul>
                            ) : null}
                            {activeContract.notes ? <p className="whitespace-pre-wrap text-meta text-ink-3">{activeContract.notes}</p> : null}
                            <ChapterContractSummarySection projectId={projectId} chapterId={chapterForActive.id} status={chapterForActive.status} summary={activeContract.summary} contract={chapterForActive.contract ?? {}} savedRevisionId={chapterForActive.savedRevisionId} onSaved={(_s, c, r) => setChapterByPath((p) => (p[chapterForActive.path] ? { ...p, [chapterForActive.path]: { ...p[chapterForActive.path], contract: c, savedRevisionId: r ?? p[chapterForActive.path].savedRevisionId } } : p))} />
                          </div>
                        </details>
                        <ChapterPrewriteChecklistDrawer
                          inline
                          projectId={projectId}
                          chapterId={chapterForActive.id}
                          onOpenStoryTarget={onOpenStoryTarget}
                        />
                      </>
                    ) : null}
                  </div>
                </div>
              </header>
              ) : null}
              <EditorPaneSplitView
                mode={viewMode}
                onNarrowChange={setEditorNarrow}
                previewSlot={(
                  <MarkdownPreview
                    manuscript
                    indentFirstLine={readingPreferences.indentFirstLine}
                    paragraphGap={readingPreferences.paragraphGap}
                    source={active.draft}
                    currentPath={active.path}
                    projectId={projectId}
                    onOpenDocument={(path) => {
                      setViewMode('edit');
                      void openByPath(path);
                    }}
                    onOpenAttachment={(path) => {
                      window.open(mediaUrl(projectId, path), '_blank', 'noopener');
                    }}
                    onBlocked={(reason) => setFeedback({ tone: 'warn', text: `该链接已被拦截：${reason}` })}
                  />
                )}
                editorSlot={(
                  <div className="flex min-h-0 flex-1">
                  {outlineOpen && outlineEntries.length > 0 ? (
                    <nav
                      aria-label="文档大纲"
                      className="w-60 shrink-0 overflow-y-auto border-r border-line-soft py-2 pl-2 pr-1"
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
                  {!focused && readingPreferences.showFormatToolbar ? (
                    <MarkdownFormatToolbar
                      disabled={active.truncated === true}
                      onFormat={(action) => setFormatRequest({ action, token: Date.now() + Math.random() })}
                    />
                  ) : null}
                  {active.truncated ? (
                    <div
                      role="alert"
                      data-testid="truncated-document-banner"
                      className="mx-4 mt-2 rounded-control border border-orange/40 bg-orange/10 px-3 py-2 text-ui text-orange"
                    >
                      此文稿超过 2MB，仅加载部分内容；为避免保存截断丢失正文，当前已设为只读。建议拆分章节后再编辑。
                    </div>
                  ) : null}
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
                      readOnly={active.truncated === true}
                      value={active.draft}
                      scrollTop={active.scrollTop}
                      onChange={(value, edit) => updateDraft(active.documentId, value, edit)}
                      onSelect={(selection) => setSelection(active.documentId, selection)}
                      onQuoteSelection={handleQuoteSelection}
                      onRewriteSelection={handleRewriteSelection}
                      onScrollTop={(scrollTop) => setScrollTop(active.documentId, scrollTop)}
                      onSave={() => void saveNow()}
                      formatRequest={formatRequest}
                      onFormatRequestHandled={(token) => setFormatRequest((curr) => (curr?.token === token ? null : curr))}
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
              />
              {!focused ? (
              <p className="mx-4 flex min-h-8 shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-line py-2 font-mono text-meta text-ink-3" role="status">
                <span>{savePhaseText(active.dirty, saveState)}</span>
                <span>·</span>
                <span title={`已剔除元数据、同步注释、链接地址与 Markdown 符号；中英文词数 ${stats.words}`}>正文 {stats.characters} 字</span>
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
                {selectedStats ? <span>· 选中 {selectedStats.characters} 字</span> : null}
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
              ) : null}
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
  if (state?.phase === 'conflict') return '存在版本冲突，请处理';
  if (state?.phase === 'unknown') return '上次保存结果未知';
  if (state?.phase === 'blocked') return '暂不可写';
  if (dirty) return '未保存';
  if (state?.phase === 'idle' && state.savedAt) {
    const at = new Date(state.savedAt);
    if (!Number.isNaN(at.getTime())) return `已保存 ${at.toLocaleTimeString('zh-CN', { hour12: false })}`;
  }
  return '已同步';
}

function DocumentDockTabs({
  documents,
  titles,
  activeDocumentId,
  startPageActive,
  startTabOpen,
  documentsTabOpen,
  dockPanels,
  dockView,
  onSelectDockView,
  onSelectDocumentsTab,
  onShowStartPage,
  onCloseDocumentsTab,
  onCloseDockPanel,
  onPopOutDockPanel,
  dockSectionLabelOf,
  maximized,
  onSelect,
  onClose,
  onCloseWorkspace,
  onToggleMaximize,
  dockSide,
  onToggleDockSide,
  dockSideHint,
  dockSideLockedReason,
}: {
  titles: Record<string, { title: string }>;
  documents: DocumentDraft[];
  activeDocumentId: string | null;
  /** 当前是否选中「开始」页；开始与文稿标签按是否打开显示，打开文稿后仍可切回开始。 */
  startPageActive: boolean;
  startTabOpen: boolean;
  documentsTabOpen: boolean;
  dockPanels: readonly DockSection[];
  dockView: DockView;
  onSelectDockView?: (view: DockView) => void;
  onSelectDocumentsTab?: () => void;
  onShowStartPage?: () => void;
  onCloseDocumentsTab: () => void;
  onCloseDockPanel?: (section: DockSection) => void;
  onPopOutDockPanel?: (section: DockSection) => void;
  dockSectionLabelOf?: (section: DockSection) => string;
  maximized: boolean;
  onSelect: (documentId: string) => void;
  onClose: (documentId: string) => void;
  onCloseWorkspace: () => void;
  onToggleMaximize: () => void;
  dockSide: 'right' | 'left';
  onToggleDockSide?: () => void;
  dockSideHint: string;
  dockSideLockedReason: string | null;
}) {
  const documentsActive = dockView === 'documents';
  const startSelected = documentsActive && startPageActive;
  const documentsTabSelected = documentsActive && !startPageActive && !activeDocumentId;
  const showStartTab = startTabOpen || startSelected;
  const showDocumentsTab = documentsTabOpen;
  const activeSectionLabel = dockView === 'documents' ? null : (dockSectionLabelOf?.(dockView) ?? dockView);
  return (
    <header className="flex min-h-10 shrink-0 items-stretch border-b border-line-soft bg-surface" data-testid="document-dock-chrome">
      <div role="tablist" aria-label="已打开文档" className="flex min-w-0 flex-1 items-stretch overflow-x-auto">
        {showStartTab ? (
          <button
            type="button"
            role="tab"
            aria-selected={startSelected}
            onClick={() => onShowStartPage?.()}
            className={cn(
              'flex shrink-0 items-center gap-1 border-r border-line-soft px-3 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
              startSelected ? 'bg-inset font-medium text-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
            )}
          >
            <Compass className="size-4 shrink-0" aria-hidden />
            开始
          </button>
        ) : null}
        {showDocumentsTab ? (
          <div
            className={cn(
              'flex shrink-0 items-stretch border-r border-line-soft transition-colors',
              documentsTabSelected ? 'bg-inset text-ink' : 'bg-surface text-ink-2 hover:bg-hover hover:text-ink',
            )}
          >
            <button
              type="button"
              role="tab"
              aria-selected={documentsTabSelected}
              onClick={() => (onSelectDocumentsTab ? onSelectDocumentsTab() : onSelectDockView?.('documents'))}
              className={cn(
                'flex shrink-0 items-center px-3 text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
                documentsTabSelected && 'font-medium',
              )}
            >
              文稿
            </button>
            <button
              type="button"
              aria-label="关闭文稿"
              title="关闭文稿"
              onClick={onCloseDocumentsTab}
              className="my-auto mr-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 transition-colors hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <Xmark className="size-3" aria-hidden />
            </button>
          </div>
        ) : null}
        {documents.map((document) => {
          const selected = documentsActive && !startPageActive && document.documentId === activeDocumentId;
          const label = titles[document.path]?.title || document.path.split('/').pop()?.replace(/\.md$/i, '') || document.path;
          return (
            <div
              key={document.documentId}
              className={cn(
                'group flex shrink-0 items-stretch border-r border-line-soft transition-colors',
                selected ? 'bg-inset text-ink' : 'bg-surface text-ink-2 hover:bg-hover hover:text-ink',
              )}
              onAuxClick={(event) => {
                if (event.button !== 1) return;
                event.preventDefault();
                onClose(document.documentId);
              }}
            >
              <button
                type="button"
                role="tab"
                aria-selected={selected}
                title={document.path}
                aria-label={`${label}（${document.path}）`}
                onClick={() => {
                  onSelectDockView?.('documents');
                  onSelect(document.documentId);
                }}
                className="flex min-w-0 max-w-[240px] flex-1 items-center gap-1 px-3 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
              >
                <span className={cn('truncate', selected && 'font-medium')}>{label}</span>
                {document.dirty ? (
                  <span aria-label="有未保存修改" title="未保存" className="size-1.5 shrink-0 rounded-full bg-orange" />
                ) : null}
              </button>
              <button
                type="button"
                aria-label={`关闭 ${document.path}`}
                title="关闭文稿"
                onClick={() => onClose(document.documentId)}
                className={cn(
                  'my-auto mr-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 transition-opacity hover:bg-hover-2 hover:text-ink focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent group-hover:opacity-100',
                  selected ? 'opacity-100' : 'opacity-0',
                )}
              >
                <Xmark className="size-3" aria-hidden />
              </button>
            </div>
          );
        })}
        {dockPanels.map((section) => {
          const selected = dockView === section;
          const label = dockSectionLabelOf?.(section) ?? section;
          return (
            <div
              key={section}
              className={cn(
                'group flex shrink-0 items-stretch border-r border-line-soft transition-colors',
                selected ? 'bg-inset text-ink' : 'bg-surface text-ink-2 hover:bg-hover hover:text-ink',
              )}
            >
              <button
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => onSelectDockView?.(section)}
                className="flex shrink-0 items-center px-3 text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
              >
                <span className={cn(selected && 'font-medium')}>{label}</span>
              </button>
              <button
                type="button"
                aria-label={`关闭${label}`}
                title="关闭"
                onClick={() => onCloseDockPanel?.(section)}
                className="my-auto mr-1 grid size-6 shrink-0 place-items-center rounded-control text-ink-3 transition-colors hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Xmark className="size-3" aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
      <div className="flex shrink-0 items-center gap-1 px-1">
        {activeSectionLabel && onPopOutDockPanel && dockView !== 'documents' ? (
          <button
            type="button"
            aria-label={`在中栏全屏打开${activeSectionLabel}`}
            title="在中栏全屏打开"
            onClick={() => onPopOutDockPanel(dockView)}
            className="grid size-8 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Expand className="size-4" aria-hidden />
          </button>
        ) : null}
        <span className="inline-flex" title={dockSideHint}>
          <ToggleButton
            variant="ghost"
            size="sm"
            aria-label="文稿栏停靠方向"
            aria-description={dockSideHint}
            isSelected={dockSide === 'left'}
            isDisabled={dockSideLockedReason !== null || onToggleDockSide === undefined}
            onChange={() => onToggleDockSide?.()}
            className={cn(toolbarIconClass, 'hidden! sm:inline-flex!')}
          >
            {dockSide === 'left' ? <LayoutLeft className="size-4" aria-hidden /> : <LayoutRight className="size-4" aria-hidden />}
          </ToggleButton>
        </span>
        <button
          type="button"
          aria-label={maximized ? '返回任务' : '放大'}
          title={maximized ? '返回任务，保留当前文稿' : '放大文稿'}
          onClick={onToggleMaximize}
          className="grid size-8 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {maximized ? <ArrowLeft className="size-4" aria-hidden /> : <Expand className="size-4" aria-hidden />}
        </button>
        <button
          type="button"
          aria-label="收起文稿工作区"
          title="收起文稿，保留草稿"
          onClick={onCloseWorkspace}
          className="grid size-8 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <Xmark className="size-4" aria-hidden />
        </button>
      </div>
    </header>
  );
}
