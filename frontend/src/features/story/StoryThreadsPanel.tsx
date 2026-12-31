import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Checkbox } from '@heroui/react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  THREAD_STATUSES,
  type StoryChapterRow,
  type StoryEntityRow,
  type StoryThreadRow,
} from '../../services/story';
import type { EvidenceSelection } from '../../state/documents';
import type { StoryCommitOutcome, StoryWriteOutcome } from '../../state/story';
import { StoryEventsPanel } from './StoryEventsPanel';
import { StoryResultPagination } from './StoryResultPagination';
import { StoryThreadNodesPanel } from './StoryThreadNodesPanel';
import {
  PAYOFF_PRIORITIES,
  ThreadPayoffBadge,
  ThreadPayoffEditFields,
  ThreadPayoffSummaryPill,
  buildThreadPatchPayload,
  emptyThreadEditForm,
  useThreadPayoffStatus,
  type ThreadEditFormState,
} from './StoryThreadPayoffControls';
import {
  storyEntityKindLabel,
  storyEntityStatusLabel,
  storyThreadStatusLabel,
  storyChapterStatusLabel,
} from './storyLabels';

type FilterMode = 'all' | 'overdue' | 'approaching' | 'scheduled';

const FILTER_OPTIONS: ReadonlyArray<{ id: FilterMode; label: string }> = [
  { id: 'all', label: '全部线索' },
  { id: 'overdue', label: '超期未收' },
  { id: 'approaching', label: '临近窗口' },
  { id: 'scheduled', label: '已排期' },
];

const URGENCY_RANK: Record<string, number> = {
  overdue: 0,
  approaching: 1,
  on_track: 2,
  unscheduled: 3,
  settled: 4,
};

const PRIORITY_RANK: Record<string, number> = {
  high: 0,
  normal: 1,
  low: 2,
};

type OptionsState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[] }
  | { kind: 'failed'; detail: string };

export function StoryThreadsPanel({
  projectId,
  threads,
  busy,
  patchingThread,
  listPageStart,
  listPageSize,
  listHasMore,
  loadingMoreList,
  emptyText,
  projectEventsOpen,
  projectEventFocusId,
  detailRefreshToken,
  eventRefreshToken,
  activeThreadNodesId,
  openingThreadId,
  editingThreadId,
  threadEditForm,
  threadEntityQuery,
  threadEntityLabels,
  threadEntityOptions,
  threadChapterQuery,
  threadChapterOptions,
  onActiveThreadNodesIdChange,
  onListPageStartChange,
  onLoadMore,
  onOpenProjectEvents,
  onCloseProjectEvents,
  onEventChanged,
  restoreThreadEventFocus,
  openSource,
  onAddThread,
  onPatchThread,
  onContinueWorkflow,
  onBeginThreadEdit,
  onCancelThreadEdit,
  onThreadEditFormChange,
  onThreadEntityQueryChange,
  onSearchThreadEntities,
  onToggleThreadEntity,
  onThreadChapterQueryChange,
  onToggleThreadChapter,
}: {
  projectId: string;
  threads: StoryThreadRow[];
  busy: boolean;
  patchingThread: string | null;
  listPageStart: number;
  listPageSize: number;
  listHasMore: boolean;
  loadingMoreList: boolean;
  emptyText: (count: number) => string;
  projectEventsOpen: boolean;
  projectEventFocusId: string | null;
  detailRefreshToken: number;
  eventRefreshToken: number;
  activeThreadNodesId: string | null;
  openingThreadId: string | null;
  editingThreadId: string | null;
  threadEditForm: ThreadEditFormState;
  threadEntityQuery: string;
  threadEntityLabels: Record<string, string>;
  threadEntityOptions: OptionsState<StoryEntityRow>;
  threadChapterQuery: string;
  threadChapterOptions: OptionsState<StoryChapterRow>;
  onActiveThreadNodesIdChange: (id: string | null) => void;
  onListPageStartChange: (start: number) => void;
  onLoadMore: () => Promise<number | null>;
  onOpenProjectEvents: (eventId: string | null) => void;
  onCloseProjectEvents: () => void;
  onEventChanged: () => void;
  restoreThreadEventFocus: () => boolean;
  openSource: (path: string, selection?: EvidenceSelection) => void;
  onAddThread: (args: {
    title: string;
    summary?: string;
    entityIds?: string[];
    payoffMinChapter?: number | null;
    payoffMaxChapter?: number | null;
    payoffPriority?: string;
    threadKind?: string;
  }) => Promise<StoryWriteOutcome>;
  onPatchThread: (
    threadId: string,
    patch: Parameters<typeof buildThreadPatchPayload>[0] extends never ? never : Record<string, unknown>,
    message: string,
  ) => Promise<StoryCommitOutcome>;
  onContinueWorkflow?: (prompt: string) => void;
  onBeginThreadEdit: (row: StoryThreadRow) => void;
  onCancelThreadEdit: () => void;
  onThreadEditFormChange: (updater: (current: ThreadEditFormState) => ThreadEditFormState) => void;
  onThreadEntityQueryChange: (query: string) => void;
  onSearchThreadEntities: () => Promise<void>;
  onToggleThreadEntity: (entityId: string) => void;
  onThreadChapterQueryChange: (query: string) => void;
  onToggleThreadChapter: (chapterId: string) => void;
}) {
  const [filterMode, setFilterMode] = useState<FilterMode>('all');
  const [query, setQuery] = useState('');
  const [creatingBusy, setCreatingBusy] = useState(false);
  const [showWindowFields, setShowWindowFields] = useState(false);
  const [threadForm, setThreadForm] = useState({
    title: '',
    summary: '',
    minCh: '',
    maxCh: '',
    priority: 'normal',
  });
  const [feedback, setFeedback] = useState<string | null>(null);
  const [autoLoadStopped, setAutoLoadStopped] = useState(false);
  const autoLoadPagesRef = useRef(0);

  const { payoffStatus, byThreadId: payoffByThreadId, reload: reloadPayoffStatus } = useThreadPayoffStatus(
    projectId,
    true,
    threads.length,
  );

  useEffect(() => {
    setAutoLoadStopped(false);
    autoLoadPagesRef.current = 0;
  }, [projectId, filterMode, query]);

  const sortedAndFiltered = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    return threads
      .filter((row) => {
        const item = payoffByThreadId.get(row.id);
        if (filterMode === 'overdue' && item?.urgency_status !== 'overdue') return false;
        if (filterMode === 'approaching' && item?.urgency_status !== 'approaching') return false;
        if (filterMode === 'scheduled' && row.payoff_min_chapter == null && row.payoff_max_chapter == null) return false;
        if (q && !`${row.title} ${row.summary}`.toLocaleLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        const ia = payoffByThreadId.get(a.id);
        const ib = payoffByThreadId.get(b.id);
        const ua = URGENCY_RANK[ia?.urgency_status ?? (a.status === 'resolved' || a.status === 'closed' ? 'settled' : 'unscheduled')] ?? 3;
        const ub = URGENCY_RANK[ib?.urgency_status ?? (b.status === 'resolved' || b.status === 'closed' ? 'settled' : 'unscheduled')] ?? 3;
        if (ua !== ub) return ua - ub;
        const pa = PRIORITY_RANK[a.payoff_priority ?? 'normal'] ?? 1;
        const pb = PRIORITY_RANK[b.payoff_priority ?? 'normal'] ?? 1;
        return pa - pb;
      });
  }, [threads, payoffByThreadId, filterMode, query]);

  const isFiltered = filterMode !== 'all' || query.trim() !== '';
  const visibleThreads = isFiltered
    ? sortedAndFiltered
    : sortedAndFiltered.slice(listPageStart, listPageStart + listPageSize);

  const expectedFilteredCount = useMemo(() => {
    if (!payoffStatus) return null;
    if (filterMode === 'overdue' && !query.trim()) return payoffStatus.overdue_count;
    if (filterMode === 'approaching' && !query.trim()) return payoffStatus.approaching_count;
    return null;
  }, [filterMode, payoffStatus, query]);

  useEffect(() => {
    if (projectEventsOpen || !isFiltered || !listHasMore || loadingMoreList || autoLoadStopped) return;
    if (expectedFilteredCount !== null && sortedAndFiltered.length >= expectedFilteredCount) return;
    if (autoLoadPagesRef.current >= 10) return;
    autoLoadPagesRef.current += 1;
    let active = true;
    void onLoadMore().then((nextStart) => {
      if (!active) return;
      if (nextStart === null) setAutoLoadStopped(true);
    });
    return () => { active = false; };
  }, [
    autoLoadStopped,
    expectedFilteredCount,
    isFiltered,
    listHasMore,
    loadingMoreList,
    onLoadMore,
    projectEventsOpen,
    sortedAndFiltered.length,
  ]);

  const submitThread = async () => {
    if (!threadForm.title.trim() || busy || creatingBusy) return;
    setCreatingBusy(true);
    setFeedback(null);
    const minN = threadForm.minCh.trim() ? Number.parseInt(threadForm.minCh.trim(), 10) : null;
    const maxN = threadForm.maxCh.trim() ? Number.parseInt(threadForm.maxCh.trim(), 10) : null;
    const outcome = await onAddThread({
      title: threadForm.title.trim(),
      ...(threadForm.summary.trim() ? { summary: threadForm.summary.trim() } : {}),
      entityIds: [],
      ...(minN !== null && !Number.isNaN(minN) ? { payoffMinChapter: minN } : {}),
      ...(maxN !== null && !Number.isNaN(maxN) ? { payoffMaxChapter: maxN } : {}),
      ...(showWindowFields ? { payoffPriority: threadForm.priority, threadKind: 'foreshadowing' } : {}),
    });
    setCreatingBusy(false);
    if (outcome === 'ok') {
      setThreadForm({ title: '', summary: '', minCh: '', maxCh: '', priority: 'normal' });
      reloadPayoffStatus();
    }
  };

  const submitThreadEdit = async () => {
    if (!editingThreadId || !threadEditForm.title.trim() || patchingThread) return;
    const message = threadEditForm.message.trim() || `更新故事线「${threadEditForm.title.trim()}」`;
    const patch = buildThreadPatchPayload(threadEditForm, threads.find((row) => row.id === editingThreadId));
    const outcome = await onPatchThread(editingThreadId, patch, message);
    if (outcome === 'ok') {
      onCancelThreadEdit();
      onThreadEditFormChange(() => emptyThreadEditForm());
      reloadPayoffStatus();
    }
  };

  const quickResolve = async (row: StoryThreadRow) => {
    if (patchingThread) return;
    setFeedback(null);
    const outcome = await onPatchThread(
      row.id,
      { status: 'resolved' },
      `标记伏笔「${row.title}」已回收兑现`,
    );
    if (outcome === 'ok') {
      setFeedback(`已标记「${row.title}」为已回收，已保存修改记录。`);
      reloadPayoffStatus();
    }
  };

  return (
    <>
      {!projectEventsOpen ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="quiet"
            data-testid="project-events-trigger"
            onClick={() => onOpenProjectEvents(null)}
          >
            项目事件
          </Button>
          <span className="text-meta text-ink-3">越接近或超过回收期限的伏笔越靠前。设好期限后，写作和审稿时会优先提醒你。</span>
          <ThreadPayoffSummaryPill status={payoffStatus} />
        </div>
      ) : null}

      {!projectEventsOpen ? (
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="伏笔状态筛选">
            {FILTER_OPTIONS.map((opt) => (
              <Button
                key={opt.id}
                size="xs"
                variant={filterMode === opt.id ? 'primary' : 'quiet'}
                aria-pressed={filterMode === opt.id}
                onClick={() => {
                  setFilterMode(opt.id);
                  onListPageStartChange(0);
                }}
              >
                {opt.label}
              </Button>
            ))}
          </div>
          <ProjectTextField
            label="搜索伏笔"
            labelClassName="sr-only"
            ariaLabel="搜索伏笔或故事线"
            className="min-w-40 flex-1 sm:max-w-64"
            placeholder="搜索伏笔或故事线…"
            value={query}
            onChange={(value) => {
              setQuery(value);
              onListPageStartChange(0);
            }}
          />
        </div>
      ) : null}

      {feedback ? <p role="status" className="text-ui text-ink-2">{feedback}</p> : null}

      {!projectEventsOpen ? (
        <ul
          className="min-h-0 flex-1 space-y-2 overflow-auto pr-1 text-ui"
          data-testid="story-thread-list"
        >
          {openingThreadId ? <li role="status" className="rounded-card border border-line-soft bg-inset px-3 py-2 text-ui text-ink-3">正在打开关联故事线…</li> : null}
          {visibleThreads.map((row) => {
            const settled = row.status === 'resolved' || row.status === 'closed';
            return (
              <li
                key={row.id}
                className="rounded-card border border-line-soft bg-surface px-3 py-3 transition-colors hover:border-line"
                data-testid="story-thread-row"
                data-story-result-card
              >
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="min-w-0 truncate font-semibold text-ink" title={row.title}>{row.title}</span>
                  <ThreadPayoffBadge item={payoffByThreadId.get(row.id)} row={row} />
                  <span className="min-w-0 flex-1 truncate text-ink-2" title={row.summary}>{row.summary}</span>
                  <span
                    className={settled
                      ? 'shrink-0 rounded-chip bg-green-tint px-2 py-0.5 text-meta text-green'
                      : 'shrink-0 rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-2'}
                    title={storyThreadStatusLabel(row.status)}
                  >
                    {storyThreadStatusLabel(row.status)}
                  </span>
                  {!settled ? (
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={patchingThread !== null || openingThreadId !== null}
                      onClick={() => { void quickResolve(row); }}
                    >
                      标记已回收
                    </Button>
                  ) : null}
                  {!settled && onContinueWorkflow ? (
                    <Button
                      size="xs"
                      variant="quiet"
                      onClick={() => {
                        onContinueWorkflow(
                          `请在接下来的剧情设计/起草中推进并回收伏笔「${row.title}」（${row.summary || '请参考故事线设定'}）。`,
                        );
                      }}
                    >
                      带入对话推进
                    </Button>
                  ) : null}
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`编辑故事线 ${row.title}`}
                    disabled={patchingThread !== null || openingThreadId !== null}
                    onClick={() => {
                      if (editingThreadId === row.id) {
                        onCancelThreadEdit();
                        return;
                      }
                      onBeginThreadEdit(row);
                    }}
                  >
                    {editingThreadId === row.id ? '取消编辑' : '编辑'}
                  </Button>
                </div>
                {editingThreadId === row.id ? (
                  <div className="mt-3 grid gap-2 rounded-control border border-line-soft bg-inset p-3 sm:grid-cols-2" aria-label={`编辑 ${row.title}`}>
                    <ProjectTextField
                      label="标题"
                      ariaLabel="编辑故事线标题"
                      value={threadEditForm.title}
                      onChange={(title) => onThreadEditFormChange((current) => ({ ...current, title }))}
                    />
                    <ProjectSelect
                      label="故事线状态"
                      ariaLabel="故事线状态"
                      value={threadEditForm.status}
                      options={THREAD_STATUSES.map((status) => ({
                        id: status, label: storyThreadStatusLabel(status),
                      }))}
                      onChange={(status) => onThreadEditFormChange((current) => ({
                        ...current, status: status ?? current.status,
                      }))}
                    />
                    <ThreadPayoffEditFields
                      payoffMinChapter={threadEditForm.payoffMinChapter}
                      payoffMaxChapter={threadEditForm.payoffMaxChapter}
                      payoffPriority={threadEditForm.payoffPriority}
                      onChange={(patch) => onThreadEditFormChange((current) => ({ ...current, ...patch }))}
                    />
                    <ProjectTextAreaField
                      label="简介"
                      ariaLabel="编辑故事线简介"
                      className="sm:col-span-2"
                      value={threadEditForm.summary}
                      onChange={(summary) => onThreadEditFormChange((current) => ({ ...current, summary }))}
                      rows={3}
                    />
                    <fieldset className="grid gap-2 rounded-chip border border-line p-2 sm:col-span-2">
                      <legend className="px-1 text-meta text-ink-2">关联人物与地点</legend>
                      <ul className="flex flex-wrap gap-1" aria-label="已关联人物与地点">
                        {threadEditForm.entityIds.map((id) => {
                          const label = threadEntityLabels[id] ?? id;
                          return (
                            <li key={id}>
                              <Button
                                size="xs"
                                variant="quiet"
                                aria-label={`移除关联 ${label}`}
                                onClick={() => onToggleThreadEntity(id)}
                              >
                                {label} ×
                              </Button>
                            </li>
                          );
                        })}
                        {threadEditForm.entityIds.length === 0 ? <li className="text-meta text-ink-3">尚未关联人物或地点。</li> : null}
                      </ul>
                      <div className="flex flex-wrap gap-2">
                        <ProjectTextField
                          label="搜索可关联人物与地点"
                          ariaLabel="搜索可关联人物与地点"
                          labelClassName="sr-only"
                          className="min-w-0 flex-1"
                          value={threadEntityQuery}
                          onChange={onThreadEntityQueryChange}
                          placeholder="按名字或简介搜索"
                        />
                        <Button size="sm" variant="ghost" onClick={() => void onSearchThreadEntities()}>
                          搜索人物与地点
                        </Button>
                      </div>
                      {threadEntityOptions.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">搜索人物与地点中…</p> : null}
                      {threadEntityOptions.kind === 'failed' ? <p role="status" className="text-meta text-red">人物与地点选项读不到：{authorErrorDetail(threadEntityOptions.detail)}</p> : null}
                      {threadEntityOptions.kind === 'ok' ? (
                        <ul className="max-h-32 space-y-1 overflow-auto text-ui" aria-label="人物与地点搜索结果">
                          {threadEntityOptions.rows.map((entity) => {
                            const selected = threadEditForm.entityIds.includes(entity.id);
                            return (
                              <li key={entity.id} className="flex items-center gap-2">
                                <span className="min-w-0 flex-1 truncate" title={entity.name}>
                                  {entity.name} · {storyEntityKindLabel(entity.kind)} · {storyEntityStatusLabel(entity.status)}
                                </span>
                                <Button
                                  size="xs"
                                  variant="quiet"
                                  aria-pressed={selected}
                                  aria-label={`${selected ? '已关联' : '关联'} ${entity.name}`}
                                  disabled={selected}
                                  onClick={() => onToggleThreadEntity(entity.id)}
                                >
                                  {selected ? '已关联' : '关联'}
                                </Button>
                              </li>
                            );
                          })}
                          {threadEntityOptions.rows.length === 0 ? <li className="text-ink-3">没有匹配的设定。</li> : null}
                        </ul>
                      ) : null}
                      <p className="text-meta text-ink-3">搜索覆盖各状态；每档最多 200 条，缩小关键词继续查找。</p>
                    </fieldset>
                    <fieldset className="grid gap-2 rounded-chip border border-line p-2 sm:col-span-2">
                      <legend className="px-1 text-meta text-ink-2">关联章节</legend>
                      <ul className="flex flex-wrap gap-1" aria-label="已关联章节">
                        {threadEditForm.chapterIds.map((id) => {
                          const chapter = threadChapterOptions.kind === 'ok'
                            ? threadChapterOptions.rows.find((item) => item.id === id)
                            : undefined;
                          const label = chapter?.title ?? id;
                          return (
                            <li key={id}>
                              <Button
                                size="xs"
                                variant="quiet"
                                aria-label={`移除章节关联 ${label}`}
                                onClick={() => onToggleThreadChapter(id)}
                              >
                                {label} ×
                              </Button>
                            </li>
                          );
                        })}
                        {threadEditForm.chapterIds.length === 0 ? <li className="text-meta text-ink-3">尚未关联章节。</li> : null}
                      </ul>
                      <ProjectTextField
                        label="筛选已登记章节"
                        ariaLabel="筛选可关联章节"
                        value={threadChapterQuery}
                        onChange={onThreadChapterQueryChange}
                        placeholder="章节标题或文稿路径"
                      />
                      {threadChapterOptions.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">读取章节中…</p> : null}
                      {threadChapterOptions.kind === 'failed' ? <p role="status" className="text-meta text-red">章节选项读不到：{authorErrorDetail(threadChapterOptions.detail)}</p> : null}
                      {threadChapterOptions.kind === 'ok' ? (
                        <ul className="max-h-32 space-y-1 overflow-auto text-ui" aria-label="可关联章节列表">
                          {threadChapterOptions.rows
                            .filter((chapter) => !threadChapterQuery.trim()
                              || `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(threadChapterQuery.trim().toLocaleLowerCase()))
                            .map((chapter) => (
                              <li key={chapter.id}>
                                <Checkbox
                                  aria-label={`关联章节 ${chapter.title}`}
                                  isSelected={threadEditForm.chapterIds.includes(chapter.id)}
                                  onChange={() => onToggleThreadChapter(chapter.id)}
                                >
                                  <Checkbox.Content className="flex min-w-0 items-center gap-2">
                                    <Checkbox.Control><Checkbox.Indicator /></Checkbox.Control>
                                    <span className="min-w-0 truncate" title={chapter.note_path}>
                                      {chapter.title} · {storyChapterStatusLabel(chapter.status)} · {chapter.note_path}
                                    </span>
                                  </Checkbox.Content>
                                </Checkbox>
                              </li>
                            ))}
                          {threadChapterOptions.rows.filter((chapter) => !threadChapterQuery.trim()
                            || `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(threadChapterQuery.trim().toLocaleLowerCase())).length === 0
                            ? <li className="text-ink-3">没有匹配章节。</li>
                            : null}
                        </ul>
                      ) : null}
                    </fieldset>
                    <details className="sm:col-span-2">
                      <summary className="cursor-pointer text-meta text-ink-3">自定义变更说明（可选，留空自动生成）</summary>
                      <ProjectTextAreaField
                        label="修改说明（保存在修改记录中）"
                        ariaLabel="本次修改说明"
                        className="mt-2"
                        value={threadEditForm.message}
                        onChange={(message) => onThreadEditFormChange((current) => ({ ...current, message }))}
                        placeholder={`默认：更新故事线「${threadEditForm.title.trim() || row.title}」`}
                        rows={2}
                      />
                    </details>
                    <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
                      <Button
                        size="sm"
                        onClick={() => void submitThreadEdit()}
                        disabled={patchingThread !== null || !threadEditForm.title.trim()}
                      >
                        {patchingThread === row.id ? '正在保存…' : '保存故事线'}
                      </Button>
                      <span className="text-meta text-ink-3">留空变更说明时将自动生成，保存会记录版本历史。</span>
                    </div>
                  </div>
                ) : null}
                <StoryThreadNodesPanel
                  key={`${projectId}:${row.id}:${detailRefreshToken}`}
                  projectId={projectId}
                  threadId={row.id}
                  payoffUrgency={payoffByThreadId.get(row.id)?.urgency_status}
                  refreshToken={detailRefreshToken}
                  eventRefreshToken={eventRefreshToken}
                  expanded={activeThreadNodesId === row.id}
                  onExpandedChange={(expanded) => onActiveThreadNodesIdChange(expanded ? row.id : null)}
                  onEventCardsRendered={restoreThreadEventFocus}
                  onOpenEvidence={openSource}
                  onOpenEvent={onOpenProjectEvents}
                />
              </li>
            );
          })}
          {sortedAndFiltered.length === 0 ? (
            <li className="py-2 text-ink-3">{isFiltered ? '当前筛选下没有匹配的故事线或伏笔。' : emptyText(threads.length)}</li>
          ) : null}
        </ul>
      ) : null}

      {!projectEventsOpen && !isFiltered ? (
        <StoryResultPagination
          label="故事线"
          start={listPageStart}
          count={threads.length}
          pageSize={listPageSize}
          hasMore={listHasMore}
          loading={loadingMoreList}
          onPageStartChange={(start) => {
            onListPageStartChange(start);
            onActiveThreadNodesIdChange(null);
          }}
          onLoadMore={onLoadMore}
        />
      ) : null}
      {!projectEventsOpen && isFiltered && listHasMore ? (
        <div className="flex flex-wrap items-center gap-2 text-meta text-ink-3" data-testid="story-thread-filtered-pagination">
          <span>
            已从已加载的 {threads.length} 条故事线中筛选出 {sortedAndFiltered.length} 条
            {expectedFilteredCount !== null && expectedFilteredCount > sortedAndFiltered.length
              ? `（全书共 ${expectedFilteredCount} 条匹配）`
              : '，仍有更多记录未加载'}
          </span>
          <Button
            size="xs"
            variant="quiet"
            disabled={loadingMoreList}
            onClick={() => {
              setAutoLoadStopped(false);
              void onLoadMore();
            }}
          >
            {loadingMoreList ? '正在加载更多故事线…' : '加载更多故事线'}
          </Button>
        </div>
      ) : null}

      <div hidden={projectEventsOpen} className="grid gap-2 rounded-card border border-line-soft bg-surface p-3 text-ui">
        <div className="flex flex-wrap items-end gap-2">
          <ProjectTextField
            label="伏笔标题"
            ariaLabel="伏笔标题"
            labelClassName="sr-only"
            className="w-40"
            inputClassName="bg-inset"
            value={threadForm.title}
            onChange={(title) => setThreadForm((current) => ({ ...current, title }))}
            placeholder="还没收束的那件事"
          />
          <ProjectTextField
            label="伏笔简介"
            ariaLabel="伏笔简介"
            labelClassName="sr-only"
            className="min-w-0 flex-1"
            inputClassName="bg-inset"
            value={threadForm.summary}
            onChange={(summary) => setThreadForm((current) => ({ ...current, summary }))}
            placeholder="一句话：它现在停在哪里"
          />
          <Button
            size="xs"
            variant="quiet"
            onClick={() => setShowWindowFields((value) => !value)}
          >
            {showWindowFields ? '收起回收窗口' : '设回收窗口'}
          </Button>
          <Button
            size="sm"
            onClick={() => void submitThread()}
            disabled={!threadForm.title.trim() || busy || creatingBusy}
          >
            登记伏笔
          </Button>
        </div>
        {showWindowFields ? (
          <div className="grid gap-2 rounded-control border border-line bg-inset p-2 sm:grid-cols-3">
            <ProjectTextField
              label="最早回收章"
              ariaLabel="新建伏笔最早回收章"
              placeholder="如 6"
              value={threadForm.minCh}
              onChange={(minCh) => setThreadForm((current) => ({ ...current, minCh }))}
            />
            <ProjectTextField
              label="最晚回收章"
              ariaLabel="新建伏笔最晚回收章"
              placeholder="如 9"
              value={threadForm.maxCh}
              onChange={(maxCh) => setThreadForm((current) => ({ ...current, maxCh }))}
            />
            <ProjectSelect
              label="优先级"
              ariaLabel="新建伏笔优先级"
              value={threadForm.priority}
              options={PAYOFF_PRIORITIES.map((item) => ({ id: item.id, label: item.label }))}
              onChange={(priority) => setThreadForm((current) => ({ ...current, priority: priority ?? current.priority }))}
            />
          </div>
        ) : null}
      </div>
      <p hidden={projectEventsOpen} className="text-ui text-ink-3">
        保存故事线修改会自动生成版本说明，也可展开填写自定义说明。
      </p>
      {projectEventsOpen ? (
        <StoryEventsPanel
          projectId={projectId}
          focusEventId={projectEventFocusId}
          onBack={onCloseProjectEvents}
          onChanged={onEventChanged}
          onOpenEvidence={openSource}
        />
      ) : null}
    </>
  );
}
