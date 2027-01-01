import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useLayoutEffect, useRef, useState, useCallback } from 'react';
import { Label, SearchField } from '@heroui/react';
import { ArrowLeft, List, Page, Plus, Search } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { parseAppLink } from '../../domain/appLinks';
import { cn } from '../../lib/utils';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { useAgentStore } from '../../state/agent';
import { workflowSourceFor } from '../../state/authorWorkflowSources';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';
import { BlueprintAgentActions, writingExcerpt } from './BlueprintAgentActions';
import { BookOutlineView } from './BookOutlineView';
import { BlueprintEditor } from './BlueprintEditor';
import { ChapterStatus } from '../chapters/ChapterStatus';
import { useChapterActions } from '../chapters/ChapterActions';
import { ChapterStatusAction } from '../chapters/ChapterStatusAction';
import { ChapterWorkflowWorkspace } from './ChapterWorkflowWorkspace';
import { BranchSandboxPanel } from './BranchSandboxPanel';
import { readStorageString, writeStorageString } from '../../lib/storage';
import { clearCreativeHandoff, openCreativeHandoff, useCreativeHandoff } from '../../state/creativeHandoff';
import { inviteBranchTeam } from '../../state/creativeTeam';
import { useChapterCreation } from './useChapterCreation';
import { fetchEntities, fetchStoryChapter } from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { BlueprintChapterActions, BlueprintChapterDeleteDialog } from './BlueprintChapterActions';
import { useBlueprintStore } from './state';
import {
  chapterIdOfScope,
  isBookScope,
  type BlueprintContent,
  type BlueprintAlignment,
  type BlueprintChapterSummary,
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
  visible = true,
  groupChatActive = false,
  onOpenDocument,
  onOpenStory,
  onOpenVersion,
  docked = false,
}: {
  projectId: string;
  visible?: boolean;
  groupChatActive?: boolean;
  sessionId?: string | null;
  onOpenDocument: (path: string) => void;
  /** 引用与故事线跳到**既有**管理面（对话/故事资料/图谱/推演剧场），蓝图不另起一套。 */
  onOpenStory?: (section: 'task' | 'story' | 'graph' | 'stage' | 'plot') => void;
  /** 打开版本管理（用于跳转审阅分支蓝图或正典提案）。 */
  onOpenVersion?: (
    tab?: 'proposals' | 'canon' | 'prose' | 'blueprint',
    proposalsView?: 'proposals' | 'workflows',
    proposalId?: string | null,
  ) => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
}) {
  const canDiscuss = visible && !groupChatActive && Boolean(sessionId || onOpenStory);
  const actions = useChapterActions();
  const openBookTask = canDiscuss && actions?.projectId === projectId && actions.sessionId === sessionId
    ? actions.openBookTask : undefined;
  const composerDraft = useAgentStore(state => (sessionId ? state.drafts[sessionId] : state.homeDrafts[projectId]) ?? '');
  const authorSource = useAgentStore(state => workflowSourceFor(state, projectId, sessionId));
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
  const [search, setSearch] = useState('');
  const [directoryOpen, setDirectoryOpen] = useState(false);
  const [ideas, setIdeas] = useState(false);
  const outlineOpen = isBookScope(scopeKey);
  const [lastChapter, setLastChapter] = useState<BlueprintChapterSummary | null>(null);
  const [comparison, setComparison] = useState<{text?: string; round?: string} | null>(null);
  const transfer = useCreativeHandoff(s => s.pending);
  const turnMarker = useAgentStore(s => {
    const projection = sessionId && s.streams[sessionId]?.projection;
    if (!projection) return '';
    const id = projection.order.at(-1);
    return id ? id + projection.turns[id]?.outcome : '';
  });
  const [passage, setPassage] = useState<{ title: string; text: string } | null>(null);
  const [stageRequest, setStageRequest] = useState<typeof navigationRequest>(null);
  const [activeTab, setActiveTab] = useState<'plan' | 'sandbox' | 'workflow'>('plan');
  const [addingChapter, setAddingChapter] = useState(false);
  const { createChapter, creating, createMessage, setCreateMessage } = useChapterCreation(projectId, fromOutline => {
    if (!fromOutline) setDraftTitle('');
    setAddingChapter(false);
    setPassage(null);
    setIdeas(false);
    setActiveTab('plan');
    setDirectoryOpen(false);
  });
  useEffect(() => {
    if (!isBookScope(scopeKey)) {
      setPassage(null);
      setIdeas(false);
    }
  }, [scopeKey]);
  const contentCard = useRef<HTMLDivElement>(null);
  const columns = useRef<HTMLDivElement>(null);
  const confirming = passage !== null;
  useLayoutEffect(() => {
    if (contentCard.current) contentCard.current.scrollTop = 0;
    if (columns.current) columns.current.scrollTop = 0;
  }, [confirming, scopeKey, outlineOpen]);
  const visibleChapters = chapters.filter((chapter) => (
    chapter.title.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())
  ));
  const selectedChapter = chapters.find(chapter => chapter.scope_key === scopeKey);
  const titleCounts = new Map<string, number>([['全书大纲', 1], ['灵感', 1]]);
  for (const row of chapters) titleCounts.set(row.title, (titleCounts.get(row.title) ?? 0) + 1);
  const chapterLabel = (row: BlueprintChapterSummary) => (titleCounts.get(row.title) ?? 0) > 1
    ? row.title + ' · ' + row.note_path : row.title;
  const scopeOptions = [
    { id: 'outline', label: '全书大纲' },
    { id: 'ideas', label: '灵感' },
    ...chapters.map(chapter => ({ id: chapter.scope_key, label: chapterLabel(chapter) })),
  ];
  // A deep link can arrive before the directory or point past its loaded pages.
  if (!outlineOpen && !selectedChapter) {
    const title = current?.project_id === projectId && current.target_ref.scope_key === scopeKey
      && current.content.kind === 'chapter' ? current.content.title : '';
    scopeOptions.push({ id: scopeKey, label: title || '章节构思' });
  }
  const [deleting, setDeleting] = useState<BlueprintChapterSummary | null>(null);
  const [chapterActionMessage, setChapterActionMessage] = useState<string | null>(null);
  const [actors, setActors] = useState<Array<{ id: string; name: string }>>([]);
  const [prefillNotice, setPrefillNotice] = useState<string | null>(null);
  const [proposalCheckNonce, setProposalCheckNonce] = useState(0);
  const wasVisible = useRef(visible);
  useEffect(() => {
    if (visible && !wasVisible.current && outlineOpen) {
      void loadCurrent(projectId, 'book');
      setProposalCheckNonce(value => value + 1);
    }
    wasVisible.current = visible;
  }, [visible, projectId, outlineOpen, loadCurrent]);
  const [workflowSyncVersion, setWorkflowSyncVersion] = useState(0);
  const bumpWorkflowSync = useCallback(() => {
    setWorkflowSyncVersion((value) => value + 1);
  }, []);
  const [handoffVersion] = useChapterWorkflowChanges(projectId, 'blueprint');
  const lastHandoff = useRef(handoffVersion);
  useEffect(() => {
    if (lastHandoff.current === handoffVersion) return;
    lastHandoff.current = handoffVersion;
    if (useBlueprintStore.getState().projectId === projectId && !isBookScope(scopeKey)) refreshBlueprint();
  }, [handoffVersion, projectId, scopeKey, refreshBlueprint]);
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
    setIdeas(false);
    setPassage(null);
    setDirectoryOpen(false);
    setStageRequest(navigationRequest);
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
    setActors([]);
    if (outlineOpen) return;
    const controller = new AbortController();
    void fetchEntities(projectId, { kind: 'character', status: 'active', limit: 60 }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted || res.kind !== 'ok') return;
        setActors(res.entities.map((row) => ({ id: row.id, name: row.name })));
      })
      .catch(() => {});
    return () => controller.abort();
  }, [projectId, outlineOpen, handoffVersion]);

  // 每次进入蓝图面都重读章节目录：Agent 可在任务面新建章节，而蓝图 store 会跨工作面
  // 保留；只在整页刷新时清空缓存会让新章节暂时消失。**同一项目内**再进入时仍保留作者
  // 已选章节，切项目后恢复该项目上次的位置。
  useEffect(() => {
    const state = useBlueprintStore.getState();
    const switched = state.projectId !== projectId;
    if (switched) setActiveTab('plan');
    const recent = switched ? readStorageString('storyide:blueprint-position:' + projectId) : state.scopeKey;
    const location = recent?.startsWith('chapter:') ? recent : 'book';
    const explicit = state.navigationRequest?.projectId === projectId;
    void loadCurrent(projectId, location).then(() => {
      const live = useBlueprintStore.getState();
      if (!explicit && live.projectId === projectId && live.scopeKey === location && live.currentStatus === 'not-found' && location !== 'book') {
        setActiveTab('plan');
        void loadCurrent(projectId, 'book');
      }
    });
    void loadChapters(projectId, null);
  }, [projectId, loadChapters, loadCurrent]);
  useEffect(() => {
    setSearch('');
    setComparison(null);
    setLastChapter(null);
    setDirectoryOpen(false);
    setDeleting(null);
    setChapterActionMessage(null);
    setDraftTitle('');
    setAddingChapter(false);
    setPassage(null);
    setIdeas(false);
    setPrefillNotice(null);
  }, [projectId]);

  useEffect(() => {
    if (current?.project_id === projectId && current.target_ref.scope_key === scopeKey)
      writeStorageString('storyide:blueprint-position:' + projectId, scopeKey);
  }, [current, projectId, scopeKey]);

  const openPlan = (next: string) => {
    setStageRequest(null);
    setDirectoryOpen(false);
    setActiveTab('plan');
    setAddingChapter(false);
    if (selectedChapter) setLastChapter(selectedChapter);
    setIdeas(next === 'ideas');
    setComparison(null);
    setPassage(null);
    setCreateMessage(null);
    setPrefillNotice(null);
    const scope = next === 'outline' || next === 'ideas' ? 'book' : next;
    if (scopeKey !== scope || !current || creating) void loadCurrent(projectId, scope);
  };

  const heading = outlineOpen ? ideas ? '灵感' : '全书大纲' : '章节构思';
  const chapterId = chapterIdOfScope(scopeKey);
  const compare = (text: string) => {
    setComparison({ text });
    setActiveTab('sandbox');
  };
  useEffect(() => {
    if (!transfer || transfer.projectId !== projectId || current?.project_id !== projectId) return;
    if (transfer.kind === 'idea') {
      if (outlineOpen && transfer.sessionId === sessionId) setIdeas(true);
    } else if (transfer.chapterId === chapterId && transfer.kind !== 'chapterIdea') {
      setComparison(transfer.kind === 'stage'
        ? { text: '来自剧场的假设 · ' + transfer.source + '\n' + transfer.text }
        : { round: transfer.sandboxId });
      setActiveTab('sandbox');
      clearCreativeHandoff(transfer);
    }
  }, [transfer, projectId, sessionId, chapterId, current, outlineOpen]);
  const moreToolsMenu = <>
    {chapterId && <Button size="sm" variant="quiet" onClick={() => setActiveTab('workflow')}>起草与审稿</Button>}
    {chapterId && <Button size="sm" variant="quiet" onClick={() => compare('')}>换个走向</Button>}
    {onOpenStory && <Button size="sm" variant="quiet" onClick={() => onOpenStory('stage')}>角色演绎剧场</Button>}
  </>;

  const handlePrefill = useCallback((text: string, checkMaterial = false) => {
    if (!canDiscuss) return;
    const agent = useAgentStore.getState();
    const before = (sessionId ? agent.drafts[sessionId] : agent.homeDrafts[projectId]) ?? '';
    // Everything following the excerpt marker is source material. Appending
    // another instruction there would silently turn the new request into prose.
    const target = agent.composerTargets[sessionId ?? 'home:' + projectId];
    const preserveDraft = (target?.projectId === projectId && !!(target.bookSelection || target.voiceTarget))
      || (checkMaterial && /(?:^|\n)以下是我选的素材，保留原意。\r?\n「/.test(before));
    const includesDraft = before.trim() && text.startsWith(before.trimEnd() + '\n\n');
    const next = preserveDraft
      ? includesDraft ? text.slice(before.trimEnd().length).trimStart() : text
      : before.trim() && !includesDraft ? before + '\n\n' + text : text;
    if (!preserveDraft) {
      if (sessionId) agent.setDraft(sessionId, next);
      else useAgentStore.setState({ homeDrafts: { ...agent.homeDrafts, [projectId]: next } });
    }
    const chapter = chapterId ? {
      id: chapterId,
      title: selectedChapter?.title || (current?.content.kind === 'chapter' && current.content.title) || '本章',
    } : null;
    agent.prefillComposer(next, { preserveDraft, targetSessionId: sessionId, blueprintTarget: { projectId, chapter } });
    setPrefillNotice(preserveDraft ? '输入框里已有素材，请先选择保留哪次请求。' : '已带入对话输入框，请审阅后发送。');
    if (!docked) {
      onOpenStory?.('task');
    }
    window.setTimeout(() => {
      const composer = document.querySelector<HTMLElement>(
        '[data-composer-input], textarea[data-testid="composer-input"], [contenteditable="true"]',
      );
      composer?.focus();
    }, 0);
  }, [canDiscuss, chapterId, current, docked, onOpenStory, projectId, selectedChapter, sessionId]);

  const explore = (prompt: string) => {
    if (!canDiscuss) return;
    const agent = useAgentStore.getState();
    agent.setWorkflow('');
    agent.setAuthorWorkflowSource(null, projectId, sessionId);
    const plot = usePlotNavigation.getState();
    if (plot.attachment?.projectId === projectId && plot.attachment.sessionId === sessionId) plot.attach(null);
    handlePrefill(prompt, true);
  };

  const prepareChapterPlot = (prompt: string) => {
    if (!sessionId || !chapterId) return;
    const chapterTitle = selectedChapter?.title || (current?.content.kind === 'chapter' ? current.content.title : undefined);
    usePlotNavigation.getState().attach({ projectId, sessionId, chapterId, chapterTitle });
    useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
    useAgentStore.getState().setWorkflow('continue_chapter');
    handlePrefill(prompt);
  };

  const writingActions = ideas || confirming || !canDiscuss || !current ? undefined
    : (material: BlueprintContent, selection?: string) => (
    <BlueprintAgentActions
      selected={Boolean(selection)}
      allowHomeDraft={canDiscuss && !sessionId}
      onExplore={canDiscuss ? explore : undefined}
      excerpt={selection || writingExcerpt(material)}
      onCompare={chapterId ? compare : undefined}
      onPlanChapter={prepareChapterPlot}
      scopeKey={scopeKey}
      sessionId={canDiscuss ? sessionId : null}
      currentDraft={composerDraft}
      chapterTitle={
        selectedChapter?.title
        || (current.content.kind === 'chapter' ? current.content.title : undefined)
      }
      chapterBeatsPrompt={
        chapterId && current.content.kind === 'chapter'
          ? `请依据《${selectedChapter?.title || current.content.title || chapterId}》的章节蓝图，先编排剧情图，等我确认后再起草正文。`
          : undefined
      }
      onPrefill={explore}
    />
  );
  const openManuscript = async () => {
    if (selectedChapter?.note_path) return onOpenDocument(selectedChapter.note_path);
    if (!chapterId) return;
    const result = await fetchStoryChapter(projectId, chapterId);
    const live = useBlueprintStore.getState();
    if (live.projectId !== projectId || live.scopeKey !== scopeKey) return;
    if (result.kind === 'ok' && result.chapter.project_id === projectId && result.chapter.id === chapterId && result.chapter.note_path) {
      onOpenDocument(result.chapter.note_path);
    } else {
      setChapterActionMessage('暂时无法打开本章正文，请刷新章节目录后再试。');
    }
  };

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
          triggerClassName="h-9 min-w-0 [&>span]:truncate pointer-coarse:min-h-11 rounded-control bg-field px-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          value={outlineOpen ? ideas ? 'ideas' : 'outline' : scopeKey}
          options={scopeOptions}
          onChange={(nextScope) => {
            if (!nextScope) return;
            openPlan(nextScope);
          }}
        />
        <Button className="h-9 shrink-0 rounded-control! pointer-coarse:min-h-11" size="sm" variant="quiet" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen((value) => !value)}>章节目录</Button>
      </div>
      <div className="grid min-h-0 min-w-0 flex-1 auto-rows-max grid-cols-1 gap-4 overflow-y-auto @3xl:auto-rows-fr @3xl:grid-cols-[280px_minmax(0,1fr)] @3xl:overflow-hidden" ref={columns} data-testid="blueprint-columns">
      <section aria-label="章节目录" className={`${directoryOpen ? 'flex' : 'hidden'} min-h-0 min-w-0 flex-col gap-2 rounded-card border border-line-soft bg-page p-3 @3xl:flex`}>
        <header className="flex h-7 shrink-0 items-center gap-2">
          <h3 className="text-ui font-medium text-ink">章节目录</h3>
          <span className="font-mono text-meta text-ink-3">{nextCursor ? '已读 ' : ''}{chapters.length} 章</span>
          <button type="button" aria-label="新建章节" title="新建章节" aria-expanded={addingChapter} className="ml-auto grid size-7 place-items-center rounded-chip bg-accent-tint text-accent-ink hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" onClick={() => setAddingChapter(v => !v)}><Plus aria-hidden className="size-3.5" /></button>
        </header>
        {chapters.length > 0 && <SearchField name="chapter-search" value={search} onChange={setSearch} variant="secondary" className="shrink-0">
          <Label className="sr-only">搜索章节</Label>
          <SearchField.Group className="flex h-8 items-center gap-1.5 rounded-control bg-field px-2.5 text-ink-3">
            <SearchField.SearchIcon className="pointer-events-none size-3.5 shrink-0 text-ink-3">
              <Search aria-hidden className="size-3.5" />
            </SearchField.SearchIcon>
            <SearchField.Input className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent" placeholder="搜索章节" />
            <SearchField.ClearButton aria-label="清空章节搜索" className="shrink-0 rounded-control p-1 text-ink-3 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
          </SearchField.Group>
        </SearchField>}
        <button type="button" aria-label="全书大纲" aria-current={outlineOpen && !ideas ? 'page' : undefined} className={`flex h-10 shrink-0 items-center gap-2 rounded-control px-2 text-left text-ui transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${outlineOpen && !ideas ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2'}`} onClick={() => openPlan('outline')}><List aria-hidden className="size-4" /><span>全书大纲</span></button>
        <button type="button" aria-label="灵感" aria-current={outlineOpen && ideas ? 'page' : undefined} className={`flex h-10 shrink-0 items-center gap-2 rounded-control px-2 text-left text-ui transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${outlineOpen && ideas ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2'}`} onClick={() => openPlan('ideas')}><Page aria-hidden className="size-4" /><span>灵感</span></button>
        {addingChapter && <div className="flex shrink-0 items-center gap-1.5">
          <ProjectTextField
            label="新建章节标题"
            labelClassName="sr-only"
            ariaLabel="新建章节标题"
            autoFocus
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === 'Escape') setAddingChapter(false);
              if (event.key === 'Enter' && draftTitle.trim()) void createChapter(draftTitle);
            }}
            className="min-w-0 flex-1"
            inputRowClassName="w-full"
            inputClassName="h-9 min-w-0 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent"
            placeholder="新章节标题"
            value={draftTitle}
            onChange={setDraftTitle}
          />
          <Button aria-label="新建章节并打开蓝图" className="h-9 shrink-0 rounded-control! bg-accent-ink px-3 dark:bg-accent dark:text-canvas" size="sm" variant="accent" disabled={creating} onClick={() => { void createChapter(draftTitle); }}>{creating ? '新建中…' : '建立'}</Button>
        </div>}
        {chaptersStatus === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取章节…</p> : null}
        {chaptersStatus === 'failed' ? <div role="alert" className="text-ui text-red"><p>章节目录读取失败：{chaptersDetail}</p><Button size="sm" variant="quiet" onClick={() => { void loadChapters(projectId, null); }}>重新读取章节目录</Button></div> : null}
        {chaptersStatus === 'unauthorized' || chaptersStatus === 'not-found' ? <p role="alert" className="text-ui text-ink-2">{chaptersDetail}</p> : null}
        {chaptersDetail && chaptersStatus === 'loading' ? <p role="status" className="text-ui text-orange">{chaptersDetail}</p> : null}

        {chapters.length > 0 && <h4 className="mt-1 px-2 text-meta text-ink-3">已建章节</h4>}
        <ul className="flex min-h-0 flex-col gap-0.5 overflow-y-auto border-t border-line-soft pt-2">
          {visibleChapters.map((chapter) => (
            <li key={chapter.chapter_id} data-blueprint-chapter={chapter.chapter_id} className={`flex h-9 min-w-0 shrink-0 items-center rounded-control pr-1 pointer-coarse:h-11 transition-colors ${!outlineOpen && scopeKey === chapter.scope_key ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2 hover:bg-hover'}`}>
              <button type="button" aria-label={chapterLabel(chapter)} aria-current={!outlineOpen && scopeKey === chapter.scope_key ? 'page' : undefined} title={`${chapterLabel(chapter)} · ${ALIGNMENT_WORDS[chapter.alignment]}${chapter.alignment === 'external-change' || chapter.alignment === 'legacy' ? '；打开本章蓝图核对' : ''}`} className="flex h-9 min-w-0 flex-1 items-center gap-2 px-2 pointer-coarse:h-11 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" onClick={() => openPlan(chapter.scope_key)}>
                <span aria-label={ALIGNMENT_WORDS[chapter.alignment]} className={`size-1.5 shrink-0 rounded-full ${chapter.alignment === 'adopted' ? 'bg-green' : chapter.alignment === 'external-change' ? 'bg-orange' : chapter.alignment === 'legacy' ? 'bg-accent' : 'bg-line-strong'}`} />
                <span className="min-w-0 flex-1 truncate" dir="auto">{chapterLabel(chapter)}</span>
                <ChapterStatus status={chapter.status} />
                {chapter.alignment === 'external-change' || chapter.alignment === 'legacy' ? <span className={`shrink-0 rounded-chip px-1.5 py-0.5 text-meta ${chapter.alignment === 'external-change' ? 'bg-orange-tint text-orange' : 'bg-field text-ink-2'}`}>{chapter.alignment === 'external-change' ? '需比较' : '未采用'}</span> : null}
              </button>
              <BlueprintChapterActions chapter={chapter} onOpenDocument={onOpenDocument} onDelete={(opener) => { deleteOpener.current = opener; setDeleting(chapter); }} />
              <span className="sr-only">{ALIGNMENT_WORDS[chapter.alignment]}</span>
            </li>
          ))}
        </ul>
        {search && visibleChapters.length === 0 && chapters.length > 0 ? (
          <p role="status" className="text-ui text-ink-3">
            已加载章节中没有匹配结果{nextCursor ? '，可继续加载更多章节。' : '。'}
          </p>
        ) : null}
        {nextCursor ? <Button size="sm" variant="quiet" className="shrink-0" onClick={() => { void loadChapters(projectId, nextCursor); }}>加载更多章节</Button> : null}
      </section>
      <div ref={contentCard} className="min-w-0 rounded-card border border-line bg-surface @3xl:h-full @3xl:min-h-0 @3xl:overflow-y-auto" data-testid="blueprint-content-card">
        <div className="flex min-h-full min-w-0 flex-col gap-3 p-4 @3xl:p-6">
      {createMessage && <p role="status" className="break-words text-ui text-ink-2">{createMessage}</p>}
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

      {current?.project_id === projectId ? (
        <>
          {currentStatus === 'empty' ? (
            <p className="sr-only">
              {isBookScope(scopeKey)
                ? '还没有全书蓝图。可以从一句故事梗概开始，也可以请助手拟一份草案。'
                : '本章还没有规划；旧章的既有目标会原样显示。'}
            </p>
          ) : null}
          {current.diagnostics.length ? (
            <ul role="status" aria-label="蓝图诊断" className="rounded-control bg-inset p-2 text-ui text-orange">
              {current.diagnostics.map((item) => (
                <li key={`${item.code}:${item.index ?? ''}`}>{authorErrorDetail(item.detail ?? item.code)}</li>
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
          {activeTab !== 'plan' ? (
            <div className="flex min-w-0 flex-wrap items-center gap-3 border-b border-line-soft pb-3">
              <Button
                size="sm"
                variant="quiet"
                aria-label="返回蓝图"
                className="shrink-0"
                onClick={() => setActiveTab('plan')}
              >
                <ArrowLeft aria-hidden className="size-3.5" />
                <span>返回蓝图</span>
              </Button>
              <h3 className="min-w-0 truncate text-body font-semibold text-ink">
                {activeTab === 'workflow' ? '起草与审稿' : '其他走向'}
                {selectedChapter?.title ? ` · ${selectedChapter.title}` : ''}
              </h3>
            </div>
          ) : null}
          {activeTab === 'plan' ? (
            <>
              <BlueprintEditor
                projectId={projectId}
                visible={visible}
                onOpenBookTask={!ideas && !confirming ? openBookTask : undefined}
                bookSession={sessionId}
                onOpenHistory={onOpenVersion ? () => onOpenVersion('blueprint') : undefined}
                proposalRefreshToken={turnMarker + ':' + proposalCheckNonce}
                outline={outlineOpen ? (book, onChange, disabled) => (
                  <>
                    {passage && (
                      <section className="grid min-w-0 gap-4" aria-label="选段建章">
                        <ProjectTextField autoFocus label="新章标题" value={passage.title} disabled={creating}
                          onChange={title => setPassage({ ...passage, title })} />
                        <p className="max-h-56 overflow-auto whitespace-pre-wrap text-body leading-7 text-ink [overflow-wrap:anywhere]">{passage.text}</p>
                        <p className="text-ui text-ink-2">保留大纲原文，只把这段放进新章的走向草稿。正文留空。</p>
                        <div className="flex flex-wrap gap-2">
                          <Button variant="accent" size="sm" disabled={creating || !passage.title.trim()} onClick={() => void createChapter(passage.title, passage.text)}>创建空章并带入章纲</Button>
                          <Button variant="quiet" size="sm" disabled={creating} onClick={() => setPassage(null)}>取消建章</Button>
                        </div>
                      </section>
                    )}
                    <div hidden={confirming}>
                      <BookOutlineView
                        key={projectId}
                        projectId={projectId}
                        value={book.structure}
                        onChange={structure => onChange({ ...book, structure })}
                        disabled={disabled || creating}
                        onOpenChapter={openPlan}
                        ideas={ideas}
                        inlineActions={writingActions ? selection => writingActions(book, selection) : undefined}
                        sessionId={sessionId}
                        onShowOriginal={() => setIdeas(false)}
                        chapterName={lastChapter?.title}
                        onUseIdea={lastChapter ? text => {
                          openCreativeHandoff({ kind: 'chapterIdea', projectId, chapterId: lastChapter.chapter_id, text });
                          openPlan(lastChapter.scope_key);
                        } : undefined}
                        onExplore={canDiscuss ? explore : undefined}
                        currentDraft={composerDraft}
                        onPrepareChapter={text => setPassage({
                          title: Array.from(text.split('\n')[0].replace(/^(?:#{1,3}|>)\s+/, '')).slice(0, 40).join(''),
                          text,
                        })}
                      />
                    </div>
                  </>
                ) : undefined}
                current={current}
                chapters={chapters.map((row) => ({ id: row.chapter_id, title: row.title }))}
                actors={actors}
                onOpenStory={onOpenStory}
                onOpenProposalLink={onOpenVersion ? handleOpenProposalLink : undefined}
                settlementRefreshToken={workflowSyncVersion + handoffVersion}
                presentation={{
                  heading,
                  onOpenOutline: () => openPlan('outline'),
                  alignment: <span className={`rounded-chip bg-field px-2 py-1 text-meta ${alignmentClass(current.alignment)}`}>{ALIGNMENT_WORDS[current.alignment]}</span>,
                  onOpenDocument: chapterId ? () => void openManuscript() : undefined,
                  chapterActions: (selectedChapter || moreToolsMenu) ? (
                    <>
                      {selectedChapter ? <ChapterStatusAction projectId={projectId} chapterId={selectedChapter.chapter_id} status={selectedChapter.status} onChanged={async () => { await loadChapters(projectId, null); await loadCurrent(projectId, scopeKey); }} /> : null}
                      {moreToolsMenu}
                    </>
                  ) : undefined,
                }}
                onRefresh={refreshBlueprint}
                writingActions={writingActions}
              />
            </>
          ) : null}
          {activeTab === 'sandbox' ? (
            chapterId ? (
              <BranchSandboxPanel
                projectId={projectId}
                chapterId={chapterId}
                defaultOpen
                sessionId={sessionId}
                sceneContext={comparison?.text}
                initialRound={comparison?.round}
                onOpenGraph={graphId => {
                  usePlotNavigation.getState().focus({ projectId, chapterId, sessionId, graphId });
                  onOpenStory?.('plot');
                }}
                onPrefillTeam={canDiscuss ? (text, graphRef) => {
                  explore(text);
                  inviteBranchTeam(projectId, sessionId, chapterId, graphRef);
                } : undefined}
                onAdoptedDraft={() => {
                  setProposalCheckNonce((value) => value + 1);
                  void refreshBlueprint();
                }}
                onPrefillAgent={sessionId && canDiscuss ? prepareChapterPlot : undefined}
                onPrefillTrial={canDiscuss ? explore : undefined}
              />
            ) : (
              <div
                className="flex flex-col gap-3 rounded-card border border-line bg-page p-4"
                data-testid="sandbox-book-scope-empty"
              >
                <p className="text-ui text-ink-2">
                  请先选择一个章节以启用分支推演，基于本章蓝图做剧情假设推演并生成蓝图提案。
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  {chapters.length > 0 ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setIdeas(false);
                        void loadCurrent(projectId, chapters[0]!.scope_key);
                      }}
                    >
                      {`选择「${chapters[0]!.title || '未命名章节'}」`}
                    </Button>
                  ) : null}
                  <Button size="sm" variant="quiet" onClick={() => openPlan('outline')}>
                    在全书大纲中选章
                  </Button>
                </div>
              </div>
            )
          ) : null}
          {activeTab === 'workflow' ? (
            <ChapterWorkflowWorkspace
              projectId={projectId}
              chapterId={chapterId}
              chapters={chapters}
              current={current}
              composerDraft={composerDraft}
              authorSourceKey={authorSourceKey}
              workflowSyncVersion={workflowSyncVersion}
              onSelectSource={(source) => {
                if (!sessionId) return;
                useAgentStore.getState().setAuthorWorkflowSource(source, projectId, sessionId);
                const plot = usePlotNavigation.getState();
                if (plot.attachment?.projectId === projectId && plot.attachment.sessionId === sessionId) plot.attach(null);
                useAgentStore.getState().setWorkflow('');
              }}
              onPrefill={handlePrefill}
              onAuditChanged={bumpWorkflowSync}
              key={JSON.stringify([projectId, chapterId])}
              stageRequest={stageRequest?.projectId === projectId && stageRequest.scopeKey === scopeKey ? stageRequest : null}
              onSelectChapter={(nextScope) => {
                setIdeas(false);
                void loadCurrent(projectId, nextScope);
              }}
              onOpenOutline={() => openPlan('outline')}
            />
          ) : null}
        </>
      ) : null}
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
          document.querySelector<HTMLButtonElement>('[aria-label="全书大纲"]')?.focus();
        }} /> : null}
    </section>
  );
}
