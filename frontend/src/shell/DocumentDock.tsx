import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { forgetEditorState } from '../components/editor/editorStateCache';
import { MarkdownPreview } from '../components/editor/MarkdownPreview';
import { RemoteChange } from '../components/editor/RemoteChange';
import { DocumentTree } from '../components/tree/DocumentTree';
import { Button as HeroButton, ToggleButton } from '@heroui/react';
import { LayoutLeft, LayoutRight, SidebarCollapse, SidebarExpand } from 'iconoir-react';
import { mediaUrl } from '../domain/preview';
import { textStats } from '../domain/markdown';
import { draftRecoveryDecision } from '../domain/recovery';
import { useDocumentsStore, type DocumentDraft } from '../state/documents';
import { recoveryStore } from '../services/recovery';
import { readDocument } from '../services/documents';
import { fetchChapters } from '../services/story';
import { useOpenPathRequest } from './useOpenRequest';
import { useTreeStore } from '../state/tree';
import { ChapterStatusAction } from '../features/chapters/ChapterStatusAction';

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
}: {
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
  /** 草稿树开合（Figma 017）：这是这一栏自己的摆法，跟文稿栏宽度无关。 */
  const [treeCollapsed, setTreeCollapsed] = useState(false);
  /**
   * UI-05：窄容器里正文优先。文件树不再是 200px 的常驻侧栏，而是按需覆盖层；
   * 容器回到宽屏时保持作者的显式选择，不偷偷改回去。
   */
  const dockRef = useRef<HTMLElement>(null);
  const narrowRef = useRef(false);
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const element = dockRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? element.clientWidth;
      // 阈值按**文稿面板**宽度判：分裂布局里桌面的文稿栏约 520px，仍应保留文件树；
      // 只有整屏窄到手机宽度（390）才默认收起，避免正文被挤成 78px。
      const next = width < 480;
      narrowRef.current = next;
      setNarrow(next);
      if (next) setTreeCollapsed(true);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const active = openDocuments.find((document) => document.documentId === activeDocumentId);
  /**
   * 文稿 → 章身份（B13）：只从服务端章节目录的 `note_path` 映射，不用文件名/标题猜。
   * 没有回调（没接蓝图面）就不取、也不画这个动作。
   */
  const [chapterByPath, setChapterByPath] = useState<
    Record<string, { id: string; title: string; status: string; savedRevisionId: string | null }>
  >({});
  const [chapterStatusEpoch, setChapterStatusEpoch] = useState(0);
  const chapterMenu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      const menu = chapterMenu.current;
      if (!menu?.open || document.querySelector('[role="alertdialog"]') || menu.contains(event.target as Node)) return;
      menu.open = false;
    };
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, []);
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
              },
            ]),
          ),
        );
      })
      .catch(() => {});
    return () => { mounted = false; };
  }, [wantsChapterActions, projectId, chapterStatusEpoch]);
  const chapterForActive = active ? chapterByPath[active.path] ?? null : null;
  const dockSideHint = dockSideLockedReason
    ?? `现在在${dockSide === 'left' ? '左' : '右'}边；按一下换到另一边。`;

  useDraftRecovery(projectId, openDocuments);
  useRecoveryCleanup();
  const recheckRemote = useRemoteWatch({ projectId });
  // Paused while a conflict is on screen: the author decides, not the timer.
  useAutosave({ projectId, delayMs: autosaveDelayMs, enabled: conflictFor === null });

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

  return (
    <section
      id="document-panel"
      ref={dockRef}
      aria-label="文稿工作区"
      className="@container relative flex h-full min-h-0 min-w-0 flex-col gap-3 overflow-hidden rounded-window bg-page-v2 p-3 text-ink shadow-figma-workspace md:p-4"
    >
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-2">
        <span className="inline-flex shrink-0" title={dockSideHint}>
          <ToggleButton
            variant="ghost"
            size="sm"
            aria-label="文稿栏停靠方向"
            aria-description={dockSideHint}
            isSelected={dockSide === 'left'}
            isDisabled={dockSideLockedReason !== null || onToggleDockSide === undefined}
            onChange={() => onToggleDockSide?.()}
            className="h-8! w-8! shrink-0 rounded-control! bg-field p-0! text-ink-2 shadow-none hover:bg-hover"
          >
            {dockSide === 'left' ? <LayoutLeft className="size-4" aria-hidden /> : <LayoutRight className="size-4" aria-hidden />}
          </ToggleButton>
        </span>
        <ToggleButton
          variant="ghost"
          size="sm"
          aria-label={treeCollapsed ? '展开草稿树' : '收起草稿树'}
          aria-description={treeCollapsed ? '展开草稿树（作者嫌正文太窄时收着）' : '收起草稿树，把宽度还给正文'}
          isSelected={treeCollapsed}
          onChange={() => setTreeCollapsed((collapsed) => !collapsed)}
          className="h-8! w-8! shrink-0 rounded-control! bg-field p-0! text-ink-2 shadow-none hover:bg-hover"
        >
          <SidebarExpand className={treeCollapsed ? 'size-4' : 'size-4 hidden'} aria-hidden />
          <SidebarCollapse className={treeCollapsed ? 'size-4 hidden' : 'size-4'} aria-hidden />
        </ToggleButton>
        <h2 className="text-title font-semibold">文稿</h2>
        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
          <ToggleButton
            variant="ghost"
            size="sm"
            onChange={setPreview}
            isSelected={preview}
            isDisabled={!active}
          >
            {preview ? '编辑' : '预览'}
          </ToggleButton>
          <HeroButton variant="tertiary" size="sm" onPress={() => void saveNow()} isDisabled={!active}>
            保存
          </HeroButton>
          <ToggleButton variant="ghost" size="sm" onChange={onToggleMaximize} isSelected={maximized}>
            {maximized ? '返回任务' : '放大'}
          </ToggleButton>
          {chapterForActive ? <details ref={chapterMenu} className="relative" onKeyDown={(event) => {
            if (event.key === 'Escape') { event.currentTarget.open = false; event.currentTarget.querySelector('summary')?.focus(); event.stopPropagation(); }
          }}>
            <summary role="button" aria-label="本章操作" className="flex h-8 cursor-pointer list-none items-center rounded-control px-2 text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">本章操作</summary>
            <div className="absolute top-full right-0 z-30 mt-2 flex w-64 max-w-[calc(100vw-80px)] flex-col items-stretch gap-1 rounded-card border border-line bg-surface p-2 shadow-overlay [&>button]:h-auto [&>button]:min-h-9 [&>button]:w-full [&>button]:justify-start [&>button]:whitespace-normal [&>button]:py-2">
          {onOpenBlueprint ? (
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
          <ChapterStatusAction projectId={projectId} chapterId={chapterForActive.id} status={chapterForActive.status} onChanged={() => setChapterStatusEpoch((value) => value + 1)} />
            </div>
          </details> : null}
          <HeroButton variant="tertiary" size="sm" onPress={onClose} aria-label="收起文稿工作区">
            收起
          </HeroButton>
        </div>
      </header>

      <DocumentTabs
        documents={openDocuments}
        activeDocumentId={activeDocumentId}
        onSelect={setActive}
        onClose={closeDocument}
      />

      <RemoteChange documentId={activeDocumentId} onRecheck={() => void recheckRemote()} />

      {/* Mounted at the place saving actually happens, and keyed by project + document so
          a notice can never be read under the wrong project. It offers "open the
          manuscript" and a read-only requery — no pairing picker, no auto-repair. */}
      <StorySyncNotice
        projectId={projectId}
        documentId={activeDocumentId}
        documentPath={active?.path ?? null}
        onOpenManuscript={(path) => void openByPath(path)}
      />

      {recoveryPrompt && (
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

      <div className="flex min-h-0 flex-1 gap-3">
        {treeCollapsed ? null : (
          // No `hidden md:flex` here: below 768px the tree was the only way to reach a
          // file, and hiding it left a narrow-window author with a document workspace
          // they could not open anything in. The header's collapse button is the
          // affordance for making room.
          <div
            data-testid="dock-tree"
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
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-card bg-surface shadow-card">
          {active ? (
            <>
              {preview ? (
                <div className="flex min-h-0 flex-1 flex-col p-3">
                  <MarkdownPreview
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
                <div className="flex min-h-0 flex-1 flex-col pt-4">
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
                      documentId={active.documentId}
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
              )}
              <p className="mx-4 flex min-h-8 shrink-0 items-center gap-2 border-t border-line py-2 font-mono text-meta text-ink-3" role="status">
                <span>{savePhaseText(active.dirty, saveState)}</span>
                <span>·</span>
                <span>{stats.words} 词 / {stats.characters} 字</span>
                <span>·</span>
                <span>
                  {active.selection && active.selection.end > active.selection.start
                    ? `选中 ${active.selection.end - active.selection.start} 字`
                    : '未选中'}
                </span>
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
            <p role="status" className="grid min-h-0 flex-1 place-content-center text-ui text-ink-3">
              没有打开的文档。
            </p>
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
}: {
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
        return (
          <li key={document.documentId} className="min-w-0 shrink-0">
            <span
              className={cn(
                'inline-flex h-8 max-w-full items-center gap-1 rounded-control py-1 pr-1 pl-2 text-ui',
                selected ? 'bg-surface text-ink shadow-card' : 'text-ink-2 hover:bg-hover',
              )}
            >
              <HeroButton
                type="button"
                size="sm"
                variant="ghost"
                aria-pressed={selected}
                onPress={() => onSelect(document.documentId)}
                className="min-w-0! justify-start! truncate! p-0! text-ui!"
              >
                {document.path}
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
                className="size-4! min-w-0! shrink-0 rounded-full! p-0! text-ui! hover:bg-hover-2"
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
