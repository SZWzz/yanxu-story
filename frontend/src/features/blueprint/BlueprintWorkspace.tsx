import { useEffect, useRef, useState, useCallback } from 'react';
import { Label, SearchField } from '@heroui/react';
import { List, NavArrowRight, Page, Plus, Search } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { parseAppLink } from '../../domain/appLinks';
import { cn } from '../../lib/utils';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { useAgentStore } from '../../state/agent';
import { BlueprintAgentActions } from './BlueprintAgentActions';
import { BookOutlineView } from './BookOutlineView';
import { BlueprintEditor } from './BlueprintEditor';
import { ChapterStatusAction } from '../chapters/ChapterStatusAction';
import { ChapterSettlementPanel } from './ChapterSettlementPanel';
import { ChapterSeamReviewPanel } from './ChapterSeamReviewPanel';
import { ChapterBlindReaderPanel } from './ChapterBlindReaderPanel';
import { ChapterWorkflowDigestBar } from './ChapterWorkflowDigestBar';
import { ChapterWorkflowPanel } from './ChapterWorkflowPanel';
import { ChapterReviewBody } from '../agent/ChapterReviewReport';
import { WorkflowSourceSelection } from './WorkflowSourceSelection';
import { BranchSandboxPanel } from './BranchSandboxPanel';
import { fetchBlueprintDrafts } from './services';
import { chapterNotePath, chapterTitleFromInput, newOperationId } from './chapterPreparation';
import { blueprintEditorIdentity, editorDraftDirty, useEditorDrafts } from './editorDrafts';
import { fetchDocumentOperation } from '../../services/documents';
import { createStoryChapter, fetchEntities } from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { BlueprintChapterActions, BlueprintChapterDeleteDialog } from './BlueprintChapterActions';
import { useBlueprintStore } from './state';
import {
  chapterIdOfScope,
  isBookScope,
  type BlueprintAlignment,
  type BlueprintChapterSummary,
  type WorkflowLocator,
} from './types';

/**
 * 蓝图工作区：章节目录与规划阅读卡对应 Figma 06 / 06c。
 * 保存、采用、成果与恢复仍由各自现有 owner 处理。
 */

const ALIGNMENT_WORDS: Record<BlueprintAlignment, string> = {
  empty: '尚未开始',
  adopted: '已采用',
  'external-change': '其他入口已改动，采用关系需重新比较',
  /**
   * 2026-11-24 作者反馈：原来写「旧章规划（未采用）」，但这一档**有内容** ——
   * 作者看到自己写的设定还在，却被标成「未采用」，会以为设定丢了。
   * 这一档的真实含义是「内容在，但没走过采用流程」，所以文案要说清这件事，
   * 并给出下一步（打开本章蓝图核对后采用）。
   */
  legacy: '有内容，尚未采用',
};

function alignmentClass(alignment: BlueprintAlignment): string {
  if (alignment === 'adopted') return 'text-green';
  if (alignment === 'external-change') return 'text-orange';
  return 'text-ink-3';
}

export function BlueprintWorkspace({
  projectId,
  sessionId = null,
  onOpenDocument,
  onOpenStory,
  onOpenVersion,
  docked = false,
}: {
  projectId: string;
  /** 当前 Agent 会话；没有会话时仍可手工编辑蓝图，只是不能预填请求。 */
  sessionId?: string | null;
  onOpenDocument: (path: string) => void;
  /** 引用与故事线跳到**既有**管理面（对话/故事资料/图谱/推演剧场），蓝图不另起一套。 */
  onOpenStory?: (section: 'task' | 'story' | 'graph' | 'stage') => void;
  /** 打开版本管理（用于跳转审阅分支蓝图或正典提案）。 */
  onOpenVersion?: (
    tab?: 'proposals' | 'canon' | 'prose' | 'blueprint',
    proposalsView?: 'proposals' | 'workflows',
    proposalId?: string | null,
  ) => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
}) {
  const composerDraft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
  const authorSource = useAgentStore((state) => state.authorWorkflowSource);
  const authorSourceKey = authorSource
    ? `${String(authorSource.kind ?? '')}:${String(
      authorSource.candidate_id ?? authorSource.run_id ?? authorSource.blueprint_revision_id ?? '',
    )}`
    : null;
  const scopeKey = useBlueprintStore((state) => state.scopeKey);
  const current = useBlueprintStore((state) => state.current);
  const currentStatus = useBlueprintStore((state) => state.currentStatus);
  const currentDetail = useBlueprintStore((state) => state.currentDetail);
  const chapters = useBlueprintStore((state) => state.chapters);
  const chaptersStatus = useBlueprintStore((state) => state.chaptersStatus);
  const chaptersDetail = useBlueprintStore((state) => state.chaptersDetail);
  const nextCursor = useBlueprintStore((state) => state.nextCursor);
  const loadCurrent = useBlueprintStore((state) => state.loadCurrent);
  const loadChapters = useBlueprintStore((state) => state.loadChapters);
  const navigationRequest = useBlueprintStore((state) => state.navigationRequest);
  const clearNavigationRequest = useBlueprintStore((state) => state.clearNavigationRequest);
  /**
   * 内容面重读时**同时**重读章节列表（2026-11-24 作者反馈）。
   *
   * 原来三处 `onRefresh` 只调 `loadCurrent` —— 采用成功后内容面变了，
   * 左侧列表的 `alignment` 还是上一次 `loadChapters` 的快照，要刷新网页才对。
   */
  const refreshBlueprint = useCallback(() => {
    void loadChapters(projectId, null);
    void loadCurrent(projectId, scopeKey);
  }, [loadChapters, loadCurrent, projectId, scopeKey]);
  const [draftTitle, setDraftTitle] = useState('');
  const [createMessage, setCreateMessage] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [search, setSearch] = useState('');
  const [directoryOpen, setDirectoryOpen] = useState(false);
  const [outlineOpen, setOutlineOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<'plan' | 'sandbox' | 'workflow'>('plan');

  const titleInput = useRef<HTMLInputElement>(null);
  const visibleChapters = chapters.filter((chapter) => chapter.title.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  const scopeOptions = [
    { id: 'outline', label: '全书大纲' },
    { id: 'book', label: '全书蓝图' },
    ...chapters.map((chapter) => ({ id: chapter.scope_key, label: chapter.title })),
  ];
  const selectedChapter = chapters.find((chapter) => chapter.scope_key === scopeKey);
  const [deleting, setDeleting] = useState<BlueprintChapterSummary | null>(null);
  const [chapterActionMessage, setChapterActionMessage] = useState<string | null>(null);
  const [actors, setActors] = useState<Array<{ id: string; name: string }>>([]);
  const [prefillNotice, setPrefillNotice] = useState<string | null>(null);
  const [pendingBranchProposalCount, setPendingBranchProposalCount] = useState(0);
  const [proposalCheckNonce, setProposalCheckNonce] = useState(0);
  const [workflowSyncVersion, setWorkflowSyncVersion] = useState(0);
  const bumpWorkflowSync = useCallback(() => {
    setWorkflowSyncVersion((value) => value + 1);
  }, []);
  const handleSettlementChanged = useCallback(() => {
    refreshBlueprint();
    bumpWorkflowSync();
  }, [refreshBlueprint, bumpWorkflowSync]);
  const handleOpenProposalLink = useCallback((link: string) => {
    if (!onOpenVersion) return;
    const target = parseAppLink(link);
    if (target?.kind === 'version-proposals') {
      onOpenVersion('proposals', 'proposals', target.proposalId ?? null);
      return;
    }
    onOpenVersion('proposals', 'proposals');
  }, [onOpenVersion]);
  const deleteOpener = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!navigationRequest || navigationRequest.projectId !== projectId) return;
    setOutlineOpen(false);
    setDirectoryOpen(false);
    setActiveTab(navigationRequest.tab);
    if (scopeKey !== navigationRequest.scopeKey || (!current && currentStatus === 'idle')) {
      void loadCurrent(projectId, navigationRequest.scopeKey);
    }
    clearNavigationRequest();
  }, [
    navigationRequest,
    projectId,
    scopeKey,
    current,
    currentStatus,
    loadCurrent,
    clearNavigationRequest,
  ]);

  useEffect(() => {
    if (!scopeKey || isBookScope(scopeKey) || typeof fetchBlueprintDrafts !== 'function') {
      setPendingBranchProposalCount(0);
      return;
    }
    const controller = new AbortController();
    void fetchBlueprintDrafts(projectId, scopeKey, { limit: 20 }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted || res.kind !== 'ok') return;
        const count = res.value.items.filter(
          (item) => item.status === 'proposed' && item.source?.kind === 'branch_sandbox',
        ).length;
        setPendingBranchProposalCount(count);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [projectId, scopeKey, proposalCheckNonce]);

  useEffect(() => {
    let active = true;
    void fetchEntities(projectId, { kind: 'character', status: 'active', limit: 60 })
      .then((res) => {
        if (!active || res.kind !== 'ok') return;
        setActors(res.entities.map((row) => ({ id: row.id, name: row.name })));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [projectId]);

  // 每次进入蓝图面都重读章节目录：Agent 可在任务面新建章节，而蓝图 store 会跨工作面
  // 保留；只在整页刷新时清空缓存会让新章节暂时消失。**同一项目内**再进入时仍保留作者
  // 已选作用域；切项目才默认回到全书蓝图。
  useEffect(() => {
    const state = useBlueprintStore.getState();
    if (state.projectId !== projectId) {
      void loadCurrent(projectId, 'book');
      void loadChapters(projectId, null);
      return;
    }
    void loadCurrent(projectId, state.scopeKey);
    void loadChapters(projectId, null);
  }, [projectId, loadChapters, loadCurrent]);
  useEffect(() => { setSearch(''); setDirectoryOpen(false); setDeleting(null); setChapterActionMessage(null); }, [projectId]);

  const heading = isBookScope(scopeKey) ? '全书蓝图' : '章节蓝图';
  const chapterId = chapterIdOfScope(scopeKey);

  const handlePrefill = useCallback((text: string) => {
    if (!sessionId) return;
    useAgentStore.getState().setDraft(sessionId, text);
    setPrefillNotice('已带入对话输入框，请审阅后发送。');
    if (!docked) {
      onOpenStory?.('task');
    }
    window.setTimeout(() => {
      const composer = document.querySelector<HTMLElement>(
        '[data-composer-input], textarea[data-testid="composer-input"], [contenteditable="true"]',
      );
      composer?.focus();
    }, 0);
  }, [docked, onOpenStory, sessionId]);

  const openWorkflowLocator = useCallback((locator: WorkflowLocator) => {
    if (locator.kind === 'agent_artifact') {
      setPrefillNotice('已跳转到对话工作区查看该成果。');
      onOpenStory?.('task');
      return;
    }
    if (selectedChapter?.note_path) {
      onOpenDocument(selectedChapter.note_path);
      return;
    }
    onOpenVersion?.();
  }, [onOpenDocument, onOpenStory, onOpenVersion, selectedChapter?.note_path]);

  /**
   * 新建章节（B07）：复用现有章创建服务（ChapterDocumentAdapter/DocumentService），带
   * operation_id，默认空章 planned。结果未知时**不重发**：先刷新章节目录看它是否已经建好。
   */
  const createChapter = async () => {
    const title = chapterTitleFromInput(draftTitle);
    const notePath = chapterNotePath(title, chapters.map((row) => row.note_path));
    const operationId = newOperationId();
    setCreating(true);
    setCreateMessage(null);
    const result = await createStoryChapter(projectId, {
      title,
      note_path: notePath,
      operation_id: operationId,
    });
    setCreating(false);
    if (result.kind === 'ok') {
      setDraftTitle('');
      await loadChapters(projectId, null);
      // 一次就拿到真实 chapter_id，并直接打开它的蓝图（不弹第二套「计划章节」身份）。
      await loadCurrent(projectId, `chapter:${result.chapter.id}`);
      setCreateMessage(`已新建章节「${result.chapter.title}」（${result.chapter.note_path}）并打开本章蓝图；它是空章，目标可留空。`);
      return;
    }
    if (result.kind === 'unknown-outcome') {
      // 结果未知先查**原 operation 的回执**（只读）：不再 POST 一次，也不凭猜测说建没建。
      const receipt = await fetchDocumentOperation(projectId, operationId);
      // 目录用这次读到的**返回值**：并发读取会跳过迟到的 set，不能等 store 落地再猜。
      const rows = await loadChapters(projectId, null);
      if (receipt.kind === 'ok' && receipt.status === 'applied') {
        // 回执说已经落下了：按**发出去的那条 note_path** 在真实目录里认回这一章。
        const created = rows.find((row) => row.note_path === notePath);
        if (created) {
          setDraftTitle('');
          await loadCurrent(projectId, created.scope_key);
          setCreateMessage(`新建回执显示已经建好「${created.title}」（${created.note_path}）；已打开它的蓝图，不要重复创建。`);
          return;
        }
        setCreateMessage('新建回执显示已经建好，但目录里还没读到它；重新读取目录后再打开，不要重复创建。');
        return;
      }
      if (receipt.kind === 'ok' && receipt.status === 'failed') {
        setCreateMessage(
          `上一次新建没有建成功${receipt.errorCode ? `（${receipt.errorCode}）` : ''}；可以换一个标题或路径重试。`,
        );
        return;
      }
      setCreateMessage('新建结果未知；已重新读取章节目录与操作回执，请确认是否已经建好，不要重复创建。');
      return;
    }
    setCreateMessage(result.kind === 'refused'
      ? `新建章节被拒绝：${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能新建章节。'
        : '新建章节失败；可以换一个标题重试。');
  };

  /**
   * 「以此提案编辑」由版本管理页发起：它把提案内容放进 `copyRequest`，这里等
   * `current` 真的读完再种进编辑器。顺序有意义——编辑器挂载时自己会按服务端基线
   * seed 一次，先种会被那一次覆盖掉。
   */
  const copyRequest = useBlueprintStore((state) => state.copyRequest);
  const clearCopyRequest = useBlueprintStore((state) => state.clearCopyRequest);
  useEffect(() => {
    if (!copyRequest || !current) return;
    if (copyRequest.projectId !== projectId || copyRequest.scopeKey !== scopeKey) return;
    const identity = blueprintEditorIdentity(projectId, scopeKey);
    const drafts = useEditorDrafts.getState();
    const existing = drafts.read(identity);
    if (existing && editorDraftDirty(existing)) {
      // 作者自己的改动优先：不覆盖，只把请求作废。
      clearCopyRequest();
      return;
    }
    drafts.seed(
      identity,
      {
        content: copyRequest.content,
        // 基线是服务端当前那一版：副本本来就和已采用版本不同，标成脏才对——
        // 干净的副本会被下一次基线 seed 悄悄盖掉。
        baseContent: current.content,
        baseContentHash: current.content_hash,
        baseAdoptedRevisionId: current.adopted_revision_id,
      },
      { replace: true },
    );
    clearCopyRequest();
  }, [copyRequest, current, projectId, scopeKey, clearCopyRequest]);

  return (
    <section aria-label="蓝图" className={cn('@container flex h-full min-h-0 w-full min-w-0 flex-col gap-4 overflow-hidden bg-surface', docked ? 'p-3' : 'p-3 @2xl:p-6')} data-testid="blueprint-workspace">
      {!docked ? (
        <header className="flex min-h-12 shrink-0 items-center gap-3 border-b border-line-soft pb-3">
          <h2 className="text-display font-semibold tracking-tight text-ink">蓝图</h2>
          {!isBookScope(scopeKey) ? <h3 className="sr-only">章节蓝图</h3> : null}
        </header>
      ) : null}
      {chapterActionMessage ? <p role="status" className="shrink-0 text-ui text-ink-2">{chapterActionMessage}</p> : null}
      <div className="flex min-w-0 items-center gap-2 @3xl:hidden">
        <ProjectSelect
          label="选择蓝图"
          ariaLabel="选择蓝图"
          labelClassName="sr-only"
          className="min-w-0 flex-1"
          triggerClassName="h-9 min-w-0 rounded-control bg-field px-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          value={outlineOpen ? 'outline' : scopeKey}
          options={scopeOptions}
          onChange={(nextScope) => {
            if (!nextScope) return;
            if (nextScope === 'outline') {
              setOutlineOpen(true);
              setDirectoryOpen(false);
              return;
            }
            setOutlineOpen(false);
            void loadCurrent(projectId, nextScope);
            setDirectoryOpen(false);
          }}
        />
        <Button className="h-9 shrink-0 rounded-control!" size="sm" variant="quiet" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen((value) => !value)}>章节目录</Button>
      </div>
      <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-4 overflow-y-auto @3xl:grid-cols-[280px_minmax(0,1fr)] @3xl:overflow-hidden" data-testid="blueprint-columns">
      <section aria-label="章节目录" className={`${directoryOpen ? 'flex' : 'hidden'} min-h-0 min-w-0 flex-col gap-2 rounded-card border border-line-soft bg-page p-3 @3xl:flex`}>
        <header className="flex h-7 shrink-0 items-center gap-2">
          <h3 className="text-ui font-medium text-ink">章节目录</h3>
          <span className="font-mono text-meta text-ink-3">{nextCursor ? '已读 ' : ''}{chapters.length} 章</span>
          <button type="button" aria-label="新建章节" className="grid size-6 place-items-center rounded-chip bg-accent-tint text-accent-ink hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" onClick={() => titleInput.current?.focus()}><Plus aria-hidden className="size-3.5" /></button>
        </header>
        <SearchField name="chapter-search" value={search} onChange={setSearch} variant="secondary" className="shrink-0">
          <Label className="sr-only">搜索章节</Label>
          <SearchField.Group className="flex h-8 items-center gap-1.5 rounded-control bg-field px-2.5 text-ink-3">
            <SearchField.SearchIcon className="pointer-events-none size-3.5 shrink-0 text-ink-3">
              <Search aria-hidden className="size-3.5" />
            </SearchField.SearchIcon>
            <SearchField.Input className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent" placeholder="搜索章节" />
            <SearchField.ClearButton aria-label="清空章节搜索" className="shrink-0 rounded-control p-1 text-ink-3 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
          </SearchField.Group>
        </SearchField>
        <button type="button" aria-label="全书大纲" aria-current={outlineOpen ? 'page' : undefined} className={`flex h-10 shrink-0 items-center gap-2 rounded-control px-2 text-left text-ui transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${outlineOpen ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2'}`} onClick={() => { setOutlineOpen(true); setDirectoryOpen(false); }}><List aria-hidden className="size-4" /><span>全书大纲</span><span className="ml-auto font-mono text-meta text-ink-3">{chapters.length} 章</span></button>
        <button type="button" aria-label="全书蓝图" aria-current={!outlineOpen && isBookScope(scopeKey) ? 'page' : undefined} className={`flex h-10 shrink-0 items-center gap-2 rounded-control px-2 text-left text-ui transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${!outlineOpen && isBookScope(scopeKey) ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2'}`} onClick={() => { setOutlineOpen(false); setDirectoryOpen(false); void loadCurrent(projectId, 'book'); }}><Page aria-hidden className="size-4" /><span>全书蓝图</span><span className="ml-auto font-mono text-meta text-ink-3">6 项</span></button>
        <div className="flex shrink-0 items-center gap-1.5">
          <ProjectTextField
            label="新建章节标题"
            labelClassName="sr-only"
            ariaLabel="新建章节标题"
            inputRef={titleInput}
            className="min-w-0 flex-1"
            inputRowClassName="w-full"
            inputClassName="h-9 min-w-0 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent"
            placeholder="新章节标题"
            value={draftTitle}
            onChange={setDraftTitle}
          />
          <Button aria-label="新建章节并打开蓝图" className="h-9 shrink-0 rounded-control! bg-accent-ink px-3 dark:bg-accent dark:text-canvas" size="sm" variant="accent" disabled={creating} onClick={() => { void createChapter(); }}>{creating ? '新建中…' : '建立'}</Button>
        </div>
        {createMessage ? <p role="status" className="break-words text-ui text-ink-2">{createMessage}</p> : null}
        {chaptersStatus === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取章节…</p> : null}
        {chaptersStatus === 'failed' ? <div role="alert" className="text-ui text-red"><p>章节目录读取失败：{chaptersDetail}</p><Button size="sm" variant="quiet" onClick={() => { void loadChapters(projectId, null); }}>重新读取章节目录</Button></div> : null}
        {chaptersStatus === 'unauthorized' || chaptersStatus === 'not-found' ? <p role="alert" className="text-ui text-ink-2">{chaptersDetail}</p> : null}
        {chaptersDetail && chaptersStatus === 'loading' ? <p role="status" className="text-ui text-orange">{chaptersDetail}</p> : null}
        {chaptersStatus === 'empty' ? <p className="text-ui text-ink-3">项目中还没有章节；全书蓝图仍可编辑与采用。</p> : null}
        <ul className="flex min-h-0 flex-col gap-0.5 overflow-y-auto border-t border-line-soft pt-2">
          {visibleChapters.map((chapter) => (
            <li key={chapter.chapter_id} data-blueprint-chapter={chapter.chapter_id} className={`flex h-9 min-w-0 shrink-0 items-center rounded-control pr-1 transition-colors ${!outlineOpen && scopeKey === chapter.scope_key ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2 hover:bg-hover'}`}>
              <button type="button" aria-label={chapter.title} aria-current={!outlineOpen && scopeKey === chapter.scope_key ? 'page' : undefined} title={`${chapter.title} · ${ALIGNMENT_WORDS[chapter.alignment]}${chapter.alignment === 'external-change' || chapter.alignment === 'legacy' ? '；打开本章蓝图核对' : ''}`} className="flex h-9 min-w-0 flex-1 items-center gap-2 px-2 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" onClick={() => { setOutlineOpen(false); setDirectoryOpen(false); void loadCurrent(projectId, chapter.scope_key); }}>
                <span aria-label={ALIGNMENT_WORDS[chapter.alignment]} className={`size-1.5 shrink-0 rounded-full ${chapter.alignment === 'adopted' ? 'bg-green' : chapter.alignment === 'external-change' ? 'bg-orange' : chapter.alignment === 'legacy' ? 'bg-accent' : 'bg-line-strong'}`} />
                <span className="min-w-0 flex-1 truncate">{chapter.title}</span>
                {chapter.alignment === 'external-change' || chapter.alignment === 'legacy' ? <span className={`shrink-0 rounded-chip px-1.5 py-0.5 text-meta ${chapter.alignment === 'external-change' ? 'bg-orange-tint text-orange' : 'bg-field text-ink-2'}`}>{chapter.alignment === 'external-change' ? '需比较' : '未采用'}</span> : null}
              </button>
              <BlueprintChapterActions chapter={chapter} onOpenDocument={onOpenDocument} onDelete={(opener) => { deleteOpener.current = opener; setDeleting(chapter); }} />
              <span className="sr-only">{ALIGNMENT_WORDS[chapter.alignment]}</span>
            </li>
          ))}
        </ul>
        {search && visibleChapters.length === 0 && chapters.length > 0 ? <p role="status" className="text-ui text-ink-3">已加载章节中没有匹配结果{nextCursor ? '，可继续加载更多章节。' : '。'}</p> : null}
        {nextCursor ? <Button size="sm" variant="quiet" className="shrink-0" onClick={() => { void loadChapters(projectId, nextCursor); }}>加载更多章节</Button> : null}
      </section>
      <div className="min-h-0 min-w-0 rounded-card border border-line bg-surface @3xl:h-full @3xl:overflow-y-auto" data-testid="blueprint-content-card">
        <div className="flex min-h-full min-w-0 flex-col gap-5 px-4 pt-4 @3xl:px-6 @3xl:pt-6">
      {outlineOpen ? (
        <BookOutlineView
          projectId={projectId}
          onOpenChapter={(nextScope) => {
            setOutlineOpen(false);
            void loadCurrent(projectId, nextScope);
          }}
        />
      ) : (
        <>
      {currentStatus === 'loading' ? (
        <p role="status" className="text-ui text-ink-3">正在读取蓝图…</p>
      ) : null}
      {currentStatus === 'failed' ? (
        <div role="alert" className="rounded-control bg-inset p-2 text-ui text-red">
          <p>蓝图读取失败：{currentDetail}</p>
          <Button className="mt-2" size="sm" variant="quiet" onClick={() => { void loadCurrent(projectId, scopeKey); }}>
            重新读取蓝图
          </Button>
        </div>
      ) : null}
      {currentStatus === 'unauthorized' ? (
        <p role="alert" className="rounded-control bg-inset p-2 text-ui text-ink-2">{currentDetail}</p>
      ) : null}
      {currentStatus === 'not-found' ? (
        <p role="alert" className="rounded-control bg-inset p-2 text-ui text-ink-2">{currentDetail}</p>
      ) : null}

      {current ? (
        <>
          {currentStatus === 'empty' ? (
            <p className="sr-only">
              {isBookScope(scopeKey)
                ? '这个项目还没有写过全书蓝图；下面是空态，不是错误。'
                : '本章还没有规划；旧章的既有目标会原样显示。'}
            </p>
          ) : null}
          {current.diagnostics.length ? (
            <ul role="status" aria-label="蓝图诊断" className="rounded-control bg-inset p-2 text-ui text-orange">
              {current.diagnostics.map((item) => (
                <li key={`${item.code}:${item.index ?? ''}`}>{item.detail ?? item.code}</li>
              ))}
            </ul>
          ) : null}
          {prefillNotice ? (
            <div
              role="status"
              data-testid="blueprint-prefill-notice"
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-accent/30 bg-accent-tint px-3 py-2 text-ui text-ink"
            >
              <span>{prefillNotice}</span>
              <Button size="xs" variant="quiet" onClick={() => setPrefillNotice(null)}>
                关闭提示
              </Button>
            </div>
          ) : null}
          {pendingBranchProposalCount > 0 ? (
            <div
              role="status"
              data-testid="pending-branch-proposal-banner"
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-accent/30 bg-accent-tint px-3 py-2 text-ui text-ink"
            >
              <span>已有待审阅的分支蓝图提案（{pendingBranchProposalCount} 条），前往审阅采用。</span>
              {onOpenVersion ? (
                <Button size="xs" variant="secondary" onClick={() => onOpenVersion('proposals', 'proposals')}>
                  前往提案收件箱
                </Button>
              ) : (
                <span className="text-meta text-ink-2">请打开「版本管理 → 提案收件箱」</span>
              )}
            </div>
          ) : null}
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <div className="relative min-w-0 max-w-full">
              <div
                role="tablist"
                aria-label="蓝图视图"
                aria-description="标签较多时可横向滚动查看更多"
                className="flex min-w-0 max-w-full items-center gap-1 overflow-x-auto rounded-control bg-inset p-0.5"
              >
                {([
                  ['plan', '规划编辑', '编辑章节目标、提纲与场景节拍'],
                  ['sandbox', '剧情分支沙盒', '基于本章蓝图做 What-If 推演并生成蓝图提案'],
                  ['workflow', '工作流与审稿', '查看起草上下文、修订与审稿记录'],
                ] as const).map(([id, label, hint]) => (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    title={hint}
                    aria-selected={activeTab === id}
                    onClick={() => setActiveTab(id)}
                    className={
                      activeTab === id
                        ? 'h-7 shrink-0 whitespace-nowrap rounded-control bg-surface px-2.5 text-ui font-medium text-ink shadow-btn'
                        : 'h-7 shrink-0 whitespace-nowrap rounded-control px-2.5 text-ui text-ink-2 hover:bg-hover'
                    }
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span
                data-testid="blueprint-tab-scroll-hint"
                aria-hidden
                className="pointer-events-none absolute inset-y-0 right-0 flex w-8 items-center justify-end rounded-r-control bg-gradient-to-l from-surface via-surface/80 to-transparent pr-1 text-ink-3 @3xl:hidden"
              >
                <NavArrowRight className="size-3" />
              </span>
            </div>
            {onOpenStory ? (
              <Button
                size="sm"
                variant="secondary"
                className="shrink-0 whitespace-nowrap"
                title="角色演绎剧场：多智能体扮演对话演练"
                onClick={() => onOpenStory('stage')}
              >
                进入角色演绎剧场
              </Button>
            ) : null}
          </div>
          {activeTab === 'plan' ? (
          <>
          <BlueprintEditor
            projectId={projectId}
            current={current}
            chapters={chapters.map((row) => ({ id: row.chapter_id, title: row.title }))}
            actors={actors}
            onOpenStory={onOpenStory}
            onOpenProposalLink={onOpenVersion ? handleOpenProposalLink : undefined}
            settlementRefreshToken={workflowSyncVersion}
            presentation={{
              heading,
              alignment: <span className={`rounded-chip bg-field px-2 py-1 text-meta ${alignmentClass(current.alignment)}`}>{ALIGNMENT_WORDS[current.alignment]}</span>,
              onOpenDocument: selectedChapter?.note_path ? () => onOpenDocument(selectedChapter.note_path) : undefined,
              chapterActions: selectedChapter ? <ChapterStatusAction projectId={projectId} chapterId={selectedChapter.chapter_id} status={selectedChapter.status} onChanged={async () => { await loadChapters(projectId, null); await loadCurrent(projectId, scopeKey); }} /> : undefined,
            }}
            onRefresh={refreshBlueprint}
          />
          {/* 提案审阅与版本历史在版本管理页；这里只留起草与工作流。 */}
          <BlueprintAgentActions
            scopeKey={scopeKey}
            sessionId={sessionId}
            currentDraft={composerDraft}
            chapterBeatsPrompt={
              chapterId && current.content.kind === 'chapter'
                ? (() => {
                    const outlineItems = Array.isArray(current.content.outline) ? current.content.outline : [];
                    const beats = Array.isArray(current.content.scene_beats) ? current.content.scene_beats : [];
                    const outlineLines = outlineItems.map((item, idx) => `${idx + 1}. ${item.text}`).join('；');
                    const beatLines = beats
                      .map((beat, idx) => `${idx + 1}. ${beat.title || beat.beat_kind}${beat.subtext ? `（${beat.subtext}）` : ''}`)
                      .join('；');
                    const title = selectedChapter?.title || current.content.title || chapterId;
                    const parts = [
                      outlineLines ? `提纲：${outlineLines}` : '',
                      beatLines ? `场景节拍：${beatLines}` : '',
                    ].filter(Boolean);
                    return `请按《${title}》的章节规划与在场人物认知边界起草本章正文${parts.length ? `。${parts.join('；')}` : '。'}`;
                  })()
                : undefined
            }
            onPrefill={handlePrefill}
          />
          </>
          ) : null}
          {activeTab === 'sandbox' ? (
            chapterId ? (
              <BranchSandboxPanel
                projectId={projectId}
                chapterId={chapterId}
                defaultOpen
                onAdoptedDraft={() => {
                  setProposalCheckNonce((value) => value + 1);
                  void refreshBlueprint();
                }}
                onPrefillAgent={sessionId ? handlePrefill : undefined}
              />
            ) : (
              <p className="rounded-control bg-inset p-3 text-ui text-ink-3">请先在左侧选择一章以启用剧情分支沙盒（基于本章蓝图做 What-If 推演并生成蓝图提案）。</p>
            )
          ) : null}
          {activeTab === 'workflow' ? (
            <>
              <ChapterWorkflowDigestBar
                projectId={projectId}
                refreshToken={workflowSyncVersion}
                onSettled={handleSettlementChanged}
              />
            </>
          ) : null}
          {activeTab === 'workflow' ? (
            chapterId ? (
              <>
                <WorkflowSourceSelection
                  projectId={projectId}
                  chapterId={chapterId}
                  adoptedRevisionId={current.adopted_revision_id}
                  blueprintHash={current.content_hash}
                  bookRevisionId={current.target_ref.book_revision_id}
                  bookHash={current.target_ref.book_hash}
                  baseRevisionId={current.chapter_revision_id}
                  currentDraft={composerDraft}
                  selectedKey={authorSourceKey}
                  onSelect={(source) => { useAgentStore.getState().setAuthorWorkflowSource(source); }}
                  onPrefill={handlePrefill}
                />
                <ChapterSettlementPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  refreshToken={workflowSyncVersion}
                  onSettled={handleSettlementChanged}
                />
                <ChapterSeamReviewPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  onAuditChanged={bumpWorkflowSync}
                />
                <ChapterBlindReaderPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  onAuditChanged={bumpWorkflowSync}
                />
                <ChapterWorkflowPanel
                  projectId={projectId}
                  chapterId={chapterId}
                  targetRef={current.target_ref}
                  onOpenLocator={openWorkflowLocator}
                />
                <ChapterReviewBody projectId={projectId} chapterId={chapterId} refreshKey={scopeKey} />
              </>
            ) : (
              <p className="rounded-control bg-inset p-3 text-ui text-ink-3">请先在左侧选择一章以查看工作流与审稿记录。</p>
            )
          ) : null}
        </>
      ) : null}
        </>
      )}
        </div>
      </div>
      </div>
      {deleting ? <BlueprintChapterDeleteDialog key={`${projectId}:${deleting.chapter_id}`} projectId={projectId} chapter={deleting}
        onClose={() => { setDeleting(null); deleteOpener.current?.focus(); }}
        onDeleted={async () => {
          if (useBlueprintStore.getState().projectId !== projectId) return;
          // 干净的正文关闭，避免一个已回收文件继续处于可写编辑面；脏稿从不强制关闭。
          const documents = useDocumentsStore.getState();
          for (const document of documents.openDocuments.filter((row) => row.path === deleting.note_path && !row.dirty)) documents.requestClose(document.documentId);
          setDeleting(null);
          setChapterActionMessage(`「${deleting.title}」的删除操作已完成，正文可在文稿回收区恢复。`);
          const rows = await loadChapters(projectId, null);
          const live = useBlueprintStore.getState();
          if (live.projectId !== projectId) return;
          if (live.scopeKey === deleting.scope_key && !rows.some((row) => row.chapter_id === deleting.chapter_id)) await loadCurrent(projectId, 'book');
          if (useTreeStore.getState().projectId === projectId) void useTreeStore.getState().load(projectId);
          document.querySelector<HTMLButtonElement>('[aria-label="全书蓝图"]')?.focus();
        }} /> : null}
    </section>
  );
}
