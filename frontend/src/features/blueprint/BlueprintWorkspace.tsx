import { useEffect, useRef, useState, useCallback } from 'react';
import { Disclosure, Label, SearchField } from '@heroui/react';
import { NavArrowRight, Page, Plus, Search } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { useAgentStore } from '../../state/agent';
import { BlueprintAgentActions } from './BlueprintAgentActions';
import { BlueprintEditor } from './BlueprintEditor';
import { ChapterStatusAction } from '../chapters/ChapterStatusAction';
import { BlueprintHistory } from './BlueprintHistory';
import { BlueprintProposalReview, type ProposalSummary } from './BlueprintProposalReview';
import { ChapterWorkflowPanel } from './ChapterWorkflowPanel';
import { ChapterReviewBody } from '../agent/ChapterReviewReport';
import { WorkflowSourceSelection } from './WorkflowSourceSelection';
import { blueprintEditorIdentity, editorDraftDirty, useEditorDrafts } from './editorDrafts';
import { chapterNotePath, chapterTitleFromInput, newOperationId } from './chapterPreparation';
import { fetchDocumentOperation } from '../../services/documents';
import { createStoryChapter } from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { BlueprintChapterActions, BlueprintChapterDeleteDialog } from './BlueprintChapterActions';
import { useBlueprintStore } from './state';
import {
  chapterIdOfScope,
  isBookScope,
  type BlueprintAlignment,
  type BlueprintContent,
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

function revisionLabel(id: string): string {
  return id.length > 24 ? `${id.slice(0, 8)}…${id.slice(-8)}` : id;
}

export function BlueprintWorkspace({
  projectId,
  sessionId = null,
  onOpenDocument,
  onOpenStory,
}: {
  projectId: string;
  /** 当前 Agent 会话；没有会话时仍可手工编辑蓝图，只是不能预填请求。 */
  sessionId?: string | null;
  onOpenDocument: (path: string) => void;
  /** 引用与故事线跳到**既有**管理面（故事资料/图谱），蓝图不另起一套。 */
  onOpenStory?: (section: 'story' | 'graph') => void;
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
  const [versionStripOpen, setVersionStripOpen] = useState(false);
  const reviewRequest = useBlueprintStore(state => state.reviewRequest);
  const reviewTarget = reviewRequest?.projectId === projectId && reviewRequest.scopeKey === scopeKey ? reviewRequest : null;
  useEffect(() => { if (reviewTarget) setVersionStripOpen(true); }, [reviewTarget?.token]);

  const titleInput = useRef<HTMLInputElement>(null);
  const [proposalSummary, setProposalSummary] = useState<{ projectId: string; scopeKey: string; value: ProposalSummary } | null>(null);
  const proposalState = proposalSummary?.projectId === projectId && proposalSummary.scopeKey === scopeKey ? proposalSummary.value : null;
  const visibleChapters = chapters.filter((chapter) => chapter.title.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  const scopeOptions = [
    { id: 'book', label: '全书蓝图' },
    ...chapters.map((chapter) => ({ id: chapter.scope_key, label: chapter.title })),
  ];
  const selectedChapter = chapters.find((chapter) => chapter.scope_key === scopeKey);
  const [deleting, setDeleting] = useState<BlueprintChapterSummary | null>(null);
  const [chapterActionMessage, setChapterActionMessage] = useState<string | null>(null);
  const deleteOpener = useRef<HTMLButtonElement | null>(null);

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

  const copyProposalToEdit = async (content: BlueprintContent): Promise<string | null> => {
    if (!current) return '蓝图尚未读取完成；稍后再试。';
    const identity = blueprintEditorIdentity(projectId, scopeKey);
    const drafts = useEditorDrafts.getState();
    const existing = drafts.read(identity);
    if (existing && editorDraftDirty(existing)) {
      return '本地还有未保存的蓝图修改；先保存或放弃，再把提案复制成手工副本。';
    }
    drafts.seed(identity, {
      content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
    }, { replace: true });
    return null;
  };

  return (
    <section aria-label="蓝图" className="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-4 overflow-hidden rounded-window bg-page-v2 p-3 shadow-figma-workspace md:p-5" data-testid="blueprint-workspace">
      <header className="flex min-h-8 shrink-0 items-center gap-3">
        <h2 className="text-display font-semibold text-ink">蓝图</h2>
        {!isBookScope(scopeKey) ? <h3 className="sr-only">章节蓝图</h3> : null}
      </header>
      {chapterActionMessage ? <p role="status" className="shrink-0 text-ui text-ink-2">{chapterActionMessage}</p> : null}
      <div className="flex min-w-0 items-center gap-2 @3xl:hidden">
        <ProjectSelect
          label="选择蓝图"
          ariaLabel="选择蓝图"
          labelClassName="sr-only"
          className="min-w-0 flex-1"
          triggerClassName="h-9 min-w-0 rounded-control bg-field px-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          value={scopeKey}
          options={scopeOptions}
          onChange={(nextScope) => {
            if (!nextScope) return;
            void loadCurrent(projectId, nextScope);
            setDirectoryOpen(false);
          }}
        />
        <Button className="h-9 shrink-0 rounded-control!" size="sm" variant="quiet" aria-expanded={directoryOpen} onClick={() => setDirectoryOpen((value) => !value)}>章节目录</Button>
      </div>
      <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-4 overflow-y-auto @3xl:grid-cols-[280px_minmax(0,1fr)] @3xl:overflow-hidden" data-testid="blueprint-columns">
      <section aria-label="章节目录" className={`${directoryOpen ? 'flex' : 'hidden'} min-h-0 min-w-0 flex-col gap-2 @3xl:flex`}>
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
        <button type="button" aria-label="全书蓝图" aria-current={isBookScope(scopeKey) ? 'page' : undefined} className={`flex h-11 shrink-0 items-center gap-2 rounded-control border-l-2 px-2 text-left text-ui hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${isBookScope(scopeKey) ? 'border-accent bg-surface font-medium text-ink' : 'border-transparent text-ink-2'}`} onClick={() => { void loadCurrent(projectId, 'book'); }}><Page aria-hidden className="size-4" /><span>全书蓝图</span><span className="ml-auto font-mono text-meta text-ink-3">6 项</span></button>
        <div className="flex shrink-0 items-center gap-1.5">
          <ProjectTextField
            label="新建章节标题"
            labelClassName="sr-only"
            ariaLabel="新建章节标题"
            inputRef={titleInput}
            className="min-w-0 flex-1"
            inputRowClassName="w-full"
            inputClassName="h-9 min-w-0 rounded-control border border-dashed border-line-strong bg-surface px-2.5 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent"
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
            <li key={chapter.chapter_id} data-blueprint-chapter={chapter.chapter_id} className={`flex h-9 min-w-0 shrink-0 items-center border-l-2 pr-1 ${scopeKey === chapter.scope_key ? 'border-accent bg-surface text-ink' : 'border-transparent text-ink-2 hover:bg-hover'}`}>
              <button type="button" aria-label={chapter.title} aria-current={scopeKey === chapter.scope_key ? 'page' : undefined} title={`${chapter.title} · ${ALIGNMENT_WORDS[chapter.alignment]}${chapter.alignment === 'external-change' || chapter.alignment === 'legacy' ? '；打开本章蓝图核对' : ''}`} className="flex h-9 min-w-0 flex-1 items-center gap-2 px-2 text-left text-ui focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" onClick={() => { void loadCurrent(projectId, chapter.scope_key); }}>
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
      <div className="min-h-0 min-w-0 rounded-card bg-surface @3xl:h-full @3xl:overflow-y-auto" data-testid="blueprint-content-card">
        <div className="flex min-h-full min-w-0 flex-col gap-5 px-4 pt-4 @3xl:px-6 @3xl:pt-6">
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
          <BlueprintEditor
            projectId={projectId}
            current={current}
            chapters={chapters.map((row) => ({ id: row.chapter_id, title: row.title }))}
            onOpenStory={onOpenStory}
            presentation={{
              heading,
              alignment: <span className={`rounded-chip bg-field px-2 py-1 text-meta ${alignmentClass(current.alignment)}`}>{ALIGNMENT_WORDS[current.alignment]}</span>,
              onOpenDocument: selectedChapter?.note_path ? () => onOpenDocument(selectedChapter.note_path) : undefined,
              chapterActions: selectedChapter ? <ChapterStatusAction projectId={projectId} chapterId={selectedChapter.chapter_id} status={selectedChapter.status} onChanged={async () => { await loadChapters(projectId, null); await loadCurrent(projectId, scopeKey); }} /> : undefined,
            }}
            onRefresh={refreshBlueprint}
          />
          {/* 版本与提案保持默认收起；诊断与未知结果留在内容面。 */}
          <Disclosure
            className={`group mt-auto border-t border-line ${proposalState?.status === 'ready' && proposalState.count > 0 ? 'bg-accent-tint' : ''}`}
            data-testid="blueprint-version-strip"
            isExpanded={versionStripOpen}
            onExpandedChange={setVersionStripOpen}
          >
            <Disclosure.Heading>
            <Disclosure.Trigger
              aria-label="版本与提案"
              className="flex min-h-11 w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-2 text-left text-ui text-ink-3 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span
                title={`规划版本 ${current.content_hash} · 采用版本 ${current.adopted_revision_id ?? '无'} · 正文版本 ${current.chapter_revision_id ?? '无'}`}
                className="contents"
              >
              <span className="min-w-0 break-all font-mono text-meta">
                规划版本 {current.content_hash.slice(0, 12)} ·{' '}
                {current.adopted_revision_id
                  ? `采用版本 ${revisionLabel(current.adopted_revision_id)}`
                  : '尚未采用任何版本'}
                {current.chapter_revision_id ? ` · 正文版本 ${revisionLabel(current.chapter_revision_id)}` : ''}
              </span>
              <span className={`text-meta ${proposalState?.status === 'failed' ? 'text-orange' : proposalState?.status === 'ready' && proposalState.count > 0 ? 'text-accent-ink' : 'text-ink-3'}`}>
                {proposalState?.status === 'failed' ? '提案读取失败' : proposalState?.status === 'ready' ? `${proposalState.hasMore ? '已读 ' : ''}${proposalState.count} 条待处理提案` : '正在读取提案…'}
              </span>
              <span className="flex-1" />
              <span className="shrink-0 text-ink-2">版本与提案</span>
              <NavArrowRight aria-hidden className="size-3 shrink-0 transition-transform group-data-[expanded=true]:rotate-90" />
              </span>
            </Disclosure.Trigger>
            </Disclosure.Heading>
            <Disclosure.Content>
            <Disclosure.Body className="flex min-w-0 flex-col gap-3 p-2">
          <BlueprintAgentActions
            scopeKey={scopeKey}
            sessionId={sessionId}
            currentDraft={composerDraft}
            onPrefill={(text) => {
              if (sessionId) useAgentStore.getState().setDraft(sessionId, text);
            }}
          />
          <BlueprintProposalReview
            targetDraftId={reviewTarget?.draftId}
            key={`${projectId}:${scopeKey}`}
            projectId={projectId}
            scopeKey={scopeKey}
            current={current}
            onCopyToEdit={copyProposalToEdit}
            onSummary={(value) => setProposalSummary({ projectId, scopeKey, value })}
            onRefresh={refreshBlueprint}
          />
          <BlueprintHistory
            projectId={projectId}
            scopeKey={scopeKey}
            current={current}
            onRefresh={refreshBlueprint}
          />
          {chapterId ? (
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
              onPrefill={(text) => {
                if (sessionId) useAgentStore.getState().setDraft(sessionId, text);
              }}
            />
          ) : null}
          {chapterId ? (
            <ChapterWorkflowPanel projectId={projectId} chapterId={chapterId} />
          ) : null}
          {chapterId ? (
            // B07：审稿可读主体是**共享 body**，蓝图面与旧对话入口同一份取数/状态/CAS。
            <ChapterReviewBody projectId={projectId} chapterId={chapterId} refreshKey={scopeKey} />
          ) : null}
            </Disclosure.Body>
            </Disclosure.Content>
          </Disclosure>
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
          document.querySelector<HTMLButtonElement>('[aria-label="全书蓝图"]')?.focus();
        }} /> : null}
    </section>
  );
}
