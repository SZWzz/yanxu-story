import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  createThreadNode,
  deleteThreadNode,
  fetchStoryEvents,
  fetchStoryEvent,
  fetchStoryPositions,
  fetchChapters,
  fetchThreadNodes,
  patchThreadNode,
  THREAD_NODE_STAGES,
  type StoryEventRow,
  type StoryChapterRow,
  type StoryPositionRow,
  type StoryThreadNodeRow,
} from '../../services/story';
import type { EvidenceSelection } from '../../state/documents';
import { StoryEvidenceList } from './StoryEvidenceList';
import { StoryResultPagination } from './StoryResultPagination';

type LoadState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[]; hasMore: boolean; offset: number }
  | { kind: 'failed'; detail: string };

const STAGE_LABELS: Record<(typeof THREAD_NODE_STAGES)[number], string> = {
  plant: '埋设',
  progress: '推进',
  payoff: '兑现',
};
const THREAD_CHILD_RESULT_PAGE_SIZE = 12;

function failureText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unknown-outcome') return `登记结果未知（${result.detail ?? '连接中断'}）`;
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'not-found') return '这条记录已经不存在';
  if (result.kind === 'refused') return result.message ?? '服务端拒绝了这次登记';
  if (result.kind === 'failed') return result.detail ?? '未知错误';
  return '未知错误';
}

function occurrenceLabel(occurrence: StoryThreadNodeRow['occurrence']): string {
  return occurrence === 'planned' ? '计划中，尚未发生' : '已发生';
}

export function StoryThreadNodesPanel({
  projectId,
  threadId,
  refreshToken,
  eventRefreshToken,
  expanded,
  onExpandedChange,
  onEventCardsRendered,
  onOpenEvidence,
  onOpenEvent,
}: {
  projectId: string;
  threadId: string;
  refreshToken: number;
  eventRefreshToken: number;
  expanded: boolean;
  onExpandedChange: (expanded: boolean) => void;
  onEventCardsRendered: () => boolean;
  onOpenEvidence: (path: string, selection: EvidenceSelection) => void;
  onOpenEvent: (eventId: string) => void;
}) {
  const [nodes, setNodes] = useState<LoadState<StoryThreadNodeRow>>({ kind: 'idle' });
  const [events, setEvents] = useState<LoadState<StoryEventRow>>({ kind: 'idle' });
  const [linkedEvents, setLinkedEvents] = useState<StoryEventRow[]>([]);
  const [pendingLinkedEventIds, setPendingLinkedEventIds] = useState<string[]>([]);
  const [positions, setPositions] = useState<LoadState<StoryPositionRow>>({ kind: 'idle' });
  const [chapters, setChapters] = useState<LoadState<StoryChapterRow>>({ kind: 'idle' });
  const [chapterFilter, setChapterFilter] = useState('');
  const [nodePageStart, setNodePageStart] = useState(0);
  const [eventCardPageStart, setEventCardPageStart] = useState(0);
  const [form, setForm] = useState({
    stage: 'plant' as (typeof THREAD_NODE_STAGES)[number],
    eventId: '', positionId: '', occurrence: 'occurred' as 'occurred' | 'planned', note: '', message: '',
  });
  const [editingNodeId, setEditingNodeId] = useState<string | null>(null);
  const [removingNodeId, setRemovingNodeId] = useState<string | null>(null);
  const [removeNodeMessage, setRemoveNodeMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [loadingMoreNodes, setLoadingMoreNodes] = useState(false);
  const [loadingMoreEvents, setLoadingMoreEvents] = useState(false);
  const [loadingMorePositions, setLoadingMorePositions] = useState(false);
  const [nodeNeedsReconcile, setNodeNeedsReconcile] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const requestId = useRef(0);
  const nodePageRequestId = useRef(0);
  const eventPageRequestId = useRef(0);
  const positionPageRequestId = useRef(0);

  useEffect(() => {
    requestId.current += 1;
    setNodes({ kind: 'idle' });
    setEvents({ kind: 'idle' });
    setLinkedEvents([]);
    setPendingLinkedEventIds([]);
    setPositions({ kind: 'idle' });
    setChapters({ kind: 'idle' });
    setChapterFilter('');
    setNodePageStart(0);
    setEventCardPageStart(0);
    setLoadingMoreNodes(false);
    setLoadingMoreEvents(false);
    setLoadingMorePositions(false);
    setNotice(null);
    setEditingNodeId(null);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    setForm({ stage: 'plant', eventId: '', positionId: '', occurrence: 'occurred', note: '', message: '' });
    setNodeNeedsReconcile(false);
    return () => { requestId.current += 1; };
  }, [projectId, threadId, refreshToken]);

  const load = (options: { keepNotice?: boolean } = {}) => {
    const id = ++requestId.current;
    if (!options.keepNotice) setNotice(null);
    setChapterFilter('');
    setNodePageStart(0);
    setEventCardPageStart(0);
    setNodes({ kind: 'loading' });
    setEvents({ kind: 'loading' });
    setPositions({ kind: 'loading' });
    setChapters({ kind: 'loading' });
    setLinkedEvents([]);
    setPendingLinkedEventIds([]);
    void Promise.all([
      fetchThreadNodes(projectId, threadId),
      fetchStoryEvents(projectId),
      fetchStoryPositions(projectId),
      fetchChapters(projectId),
    ]).then(([nodeResult, eventResult, positionResult, chapterResult]) => {
      if (requestId.current !== id) return;
      setNodes(nodeResult.kind === 'ok'
        ? { kind: 'ok', rows: nodeResult.nodes, hasMore: nodeResult.hasMore ?? false, offset: nodeResult.nodes.length }
        : { kind: 'failed', detail: failureText(nodeResult) });
      if (nodeResult.kind === 'ok') setNodeNeedsReconcile(false);
      setEvents(eventResult.kind === 'ok'
        ? { kind: 'ok', rows: eventResult.events, hasMore: eventResult.hasMore ?? false, offset: eventResult.events.length }
        : { kind: 'failed', detail: failureText(eventResult) });
      setPositions(positionResult.kind === 'ok'
        ? { kind: 'ok', rows: positionResult.positions, hasMore: positionResult.hasMore ?? false, offset: positionResult.positions.length }
        : { kind: 'failed', detail: failureText(positionResult) });
      setChapters(chapterResult.kind === 'ok'
        ? { kind: 'ok', rows: chapterResult.chapters, hasMore: false, offset: chapterResult.chapters.length }
        : { kind: 'failed', detail: failureText(chapterResult) });
      const pageEventIds = new Set(eventResult.kind === 'ok' ? eventResult.events.map((event) => event.id) : []);
      const linkedEventIds = nodeResult.kind === 'ok'
        ? [...new Set(nodeResult.nodes.flatMap((node) => node.event_id ? [node.event_id] : []))]
        : [];
      const missingLinkedIds = linkedEventIds.filter((eventId) => !pageEventIds.has(eventId));
      setPendingLinkedEventIds(missingLinkedIds);
      if (missingLinkedIds.length > 0) {
        void Promise.all(missingLinkedIds.map((eventId) => fetchStoryEvent(projectId, eventId)))
          .then((results) => {
            if (requestId.current !== id) return;
            setLinkedEvents(results.flatMap((result) => result.kind === 'ok' ? [result.event] : []));
            setPendingLinkedEventIds([]);
          })
          .catch(() => {
            if (requestId.current !== id) return;
            setPendingLinkedEventIds([]);
          });
      }
    });
  };

  useEffect(() => {
    if (expanded && nodes.kind === 'idle') load({ keepNotice: true });
    else if (expanded && eventRefreshToken > 0) load({ keepNotice: true });
  }, [expanded, eventRefreshToken]);

  const loadMoreNodes = async (): Promise<boolean> => {
    if (nodes.kind !== 'ok' || !nodes.hasMore || loadingMoreNodes) return false;
    const loadGeneration = requestId.current;
    const pageRequest = ++nodePageRequestId.current;
    setLoadingMoreNodes(true);
    const result = await fetchThreadNodes(projectId, threadId, { limit: 50, offset: nodes.offset });
    if (requestId.current !== loadGeneration || nodePageRequestId.current !== pageRequest) return false;
    setLoadingMoreNodes(false);
    if (result.kind !== 'ok') {
      setNotice(`后续进展记录读不到：${failureText(result)}`);
      return false;
    }
    setNodes((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.nodes.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.nodes.length,
      }
      : current);
    const linkedIds = [...new Set(result.nodes.flatMap((node) => node.event_id ? [node.event_id] : []))];
    const knownEventIds = new Set([...eventsById.keys(), ...pendingLinkedEventIds]);
    const missingLinkedIds = linkedIds.filter((eventId) => !knownEventIds.has(eventId));
    if (missingLinkedIds.length > 0) {
      const missingSet = new Set(missingLinkedIds);
      setPendingLinkedEventIds((current) => [...new Set([...current, ...missingLinkedIds])]);
      void Promise.all(missingLinkedIds.map((eventId) => fetchStoryEvent(projectId, eventId)))
        .then((results) => {
          if (requestId.current !== loadGeneration || nodePageRequestId.current !== pageRequest) return;
          const loaded = results.flatMap((detail) => detail.kind === 'ok' ? [detail.event] : []);
          setLinkedEvents((current) => {
            const byId = new Map(current.map((event) => [event.id, event]));
            loaded.forEach((event) => byId.set(event.id, event));
            return [...byId.values()];
          });
          setPendingLinkedEventIds((current) => current.filter((eventId) => !missingSet.has(eventId)));
        })
        .catch(() => {
          if (requestId.current !== loadGeneration || nodePageRequestId.current !== pageRequest) return;
          setPendingLinkedEventIds((current) => current.filter((eventId) => !missingSet.has(eventId)));
        });
    }
    return result.nodes.length > 0;
  };

  const loadMoreEvents = async () => {
    if (events.kind !== 'ok' || !events.hasMore || loadingMoreEvents) return;
    const loadGeneration = requestId.current;
    const pageRequest = ++eventPageRequestId.current;
    setLoadingMoreEvents(true);
    const result = await fetchStoryEvents(projectId, { limit: 50, offset: events.offset });
    if (requestId.current !== loadGeneration || eventPageRequestId.current !== pageRequest) return;
    setLoadingMoreEvents(false);
    if (result.kind !== 'ok') {
      setNotice(`后续事件读不到：${failureText(result)}`);
      return;
    }
    setEvents((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.events.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.events.length,
      }
      : current);
  };

  const loadMorePositions = async () => {
    if (positions.kind !== 'ok' || !positions.hasMore || loadingMorePositions) return;
    const loadGeneration = requestId.current;
    const pageRequest = ++positionPageRequestId.current;
    setLoadingMorePositions(true);
    const result = await fetchStoryPositions(projectId, { limit: 50, offset: positions.offset });
    if (requestId.current !== loadGeneration || positionPageRequestId.current !== pageRequest) return;
    setLoadingMorePositions(false);
    if (result.kind !== 'ok') {
      setNotice(`后续故事位置读不到：${failureText(result)}`);
      return;
    }
    setPositions((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.positions.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.positions.length,
      }
      : current);
  };

  const toggle = () => {
    onExpandedChange(!expanded);
  };

  const linkedEventIds = nodes.kind === 'ok'
    ? [...new Set(nodes.rows.flatMap((node) => node.event_id ? [node.event_id] : []))]
    : [];
  const linkedEventIdSet = new Set(linkedEventIds);
  const eventChoices = [
    ...(events.kind === 'ok' ? events.rows : []),
    ...linkedEvents.filter((event) => linkedEventIdSet.has(event.id)),
  ];
  const eventsById = new Map(eventChoices.map((event) => [event.id, event]));
  const selectedEvent = eventsById.get(form.eventId);
  const positionsById = new Map((positions.kind === 'ok' ? positions.rows : []).map((position) => [position.id, position]));
  const chaptersById = new Map((chapters.kind === 'ok' ? chapters.rows : []).map((chapter) => [chapter.id, chapter]));
  const visibleNodes = nodes.kind === 'ok'
    ? nodes.rows.filter((node) => {
      if (!chapterFilter) return true;
      const event = node.event_id ? eventsById.get(node.event_id) : undefined;
      const positionId = node.position_id ?? event?.position_id;
      return positionId ? positionsById.get(positionId)?.chapter_id === chapterFilter : false;
    })
    : [];
  const visibleNodePage = visibleNodes.slice(
    nodePageStart,
    nodePageStart + THREAD_CHILD_RESULT_PAGE_SIZE,
  );
  const loadNextNodePage = async () => {
    const nextStart = visibleNodes.length;
    return await loadMoreNodes() ? nextStart : null;
  };
  const nodesWithoutKnownPosition = nodes.kind === 'ok'
    ? nodes.rows.filter((node) => {
      const event = node.event_id ? eventsById.get(node.event_id) : undefined;
      const positionId = node.position_id ?? event?.position_id;
      return !positionId || !positionsById.has(positionId);
    }).length
    : 0;

  useEffect(() => {
    if (expanded) onEventCardsRendered();
  }, [expanded, nodes, events, linkedEvents, onEventCardsRendered]);

  const resetNodeForm = () => {
    setEditingNodeId(null);
    setForm({ stage: 'plant', eventId: '', positionId: '', occurrence: 'occurred', note: '', message: '' });
  };

  const saveNode = async () => {
    if (!form.message.trim() || saving || nodeNeedsReconcile || nodes.kind !== 'ok') return;
    const existing = editingNodeId ? nodes.rows.find((node) => node.id === editingNodeId) : undefined;
    if (editingNodeId && !existing) {
      setNotice('这条进展已不在当前列表；请重新读取后再编辑。');
      return;
    }
    setSaving(true);
    setNotice(null);
    const fields = {
      stage: form.stage,
      event_id: form.eventId || null,
      position_id: form.positionId || null,
      // A linked event owns whether this node already happened. Let the server inherit it.
      ...(form.eventId ? {} : { occurrence: form.occurrence }),
      note: form.note.trim(),
    };
    const result = existing
      ? await patchThreadNode(
        projectId, existing.id, fields, existing.revision_id, existing.updated_at, form.message.trim(),
      )
      : await createThreadNode(projectId, threadId, {
        stage: form.stage,
        ...(form.eventId ? { eventId: form.eventId } : {}),
        ...(form.positionId ? { positionId: form.positionId } : {}),
        ...(form.eventId ? {} : { occurrence: form.occurrence }),
        ...(form.note.trim() ? { note: form.note.trim() } : {}),
        message: form.message.trim(),
      });
    setSaving(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setNodeNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? `进展${existing ? '编辑' : '登记'}结果未知。请重新读取进展核对，再决定是否重试。`
        : `故事线进展未${existing ? '保存' : '登记'}：${failureText(result)}`);
      return;
    }
    setNodes((current) => current.kind === 'ok'
      ? {
        ...current,
        rows: existing
          ? current.rows.map((node) => node.id === result.row.id ? result.row : node)
          : [...current.rows, result.row],
        offset: existing ? current.offset : current.offset + 1,
      }
      : current);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    resetNodeForm();
    setNotice(`故事线进展${existing ? '已更新' : '已登记'}；Story Commit ${result.storyCommit.id}。`);
  };

  const editNode = (node: StoryThreadNodeRow) => {
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    setEditingNodeId(node.id);
    setForm({
      stage: node.stage,
      eventId: node.event_id ?? '',
      positionId: node.position_id ?? '',
      occurrence: node.occurrence,
      note: node.note,
      message: '',
    });
  };

  const removeNode = async (node: StoryThreadNodeRow) => {
    if (!removeNodeMessage.trim() || saving || nodeNeedsReconcile) return;
    setSaving(true);
    setNotice(null);
    const result = await deleteThreadNode(projectId, node, removeNodeMessage.trim());
    setSaving(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setNodeNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? '进展移除结果未知。请重新读取进展核对，再决定是否重试。'
        : `进展未移除：${failureText(result)}`);
      return;
    }
    setNodes((current) => current.kind === 'ok'
      ? { ...current, rows: current.rows.filter((item) => item.id !== node.id), offset: Math.max(0, current.offset - 1) }
      : current);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    if (editingNodeId === node.id) resetNodeForm();
    setNotice(`故事线进展已移除；Story Commit ${result.storyCommit.id}。`);
  };

  return (
    <section className="mt-2 border-t border-line pt-2" aria-label="故事线进展">
      <Button
        size="xs"
        variant="quiet"
        aria-expanded={expanded}
        aria-controls={`thread-nodes-${threadId}`}
        onClick={toggle}
      >
        {expanded ? '收起进展' : '查看章节进展'}
      </Button>
      {expanded ? <div id={`thread-nodes-${threadId}`} className="mt-2 space-y-2">
        <Button size="xs" variant="quiet" disabled={saving} onClick={() => load()}>
          重新读取进展与事件选项
        </Button>
        {nodeNeedsReconcile ? (
          <p role="status" className="text-[11px] text-red">上次进展写入的结果未知。完成重新读取前不能再次编辑。</p>
        ) : null}
        {nodes.kind === 'loading' ? <p role="status" className="text-[11px] text-ink-3">读取故事线进展中…</p> : null}
        {nodes.kind === 'failed' ? <p role="status" className="text-[11px] text-red">进展记录读不到：{nodes.detail}</p> : null}
        {nodes.kind === 'ok' && nodes.rows.length === 0 ? <p className="text-[11px] text-ink-3">这条故事线还没有进展记录。</p> : null}
        {chapters.kind === 'failed' ? (
          <p role="status" className="text-[11px] text-red">章节列表读不到，不能核对进展所属章节：{chapters.detail}</p>
        ) : null}
        {positions.kind === 'failed' ? (
          <p role="status" className="text-[11px] text-red">故事时点读不到，不能核对进展所属章节：{positions.detail}</p>
        ) : null}
        {nodes.kind === 'ok' && nodes.rows.length > 0 ? (
          <label className="grid max-w-sm gap-1 text-[11px] text-ink-2">
            按章节筛选进展
            <select
              aria-label="按章节筛选进展"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={chapterFilter}
              disabled={chapters.kind !== 'ok' || positions.kind !== 'ok'}
              onChange={(event) => {
                setChapterFilter(event.target.value);
                setNodePageStart(0);
              }}
            >
              <option value="">全部章节</option>
              {chapters.kind === 'ok' ? chapters.rows.map((chapter) => (
                <option key={chapter.id} value={chapter.id}>{chapter.title}</option>
              )) : null}
            </select>
          </label>
        ) : null}
        {chapterFilter && nodesWithoutKnownPosition > 0 ? (
          <p role="status" className="text-[11px] text-ink-3">
            有 {nodesWithoutKnownPosition} 条进展未绑定可读故事时点，当前章节筛选不包含这些进展。
          </p>
        ) : null}
        {chapterFilter && pendingLinkedEventIds.length > 0 ? (
          <p role="status" className="text-[11px] text-ink-3">
            还有 {pendingLinkedEventIds.length} 条进展关联事件正在读取，当前章节筛选结果尚未完整。
          </p>
        ) : null}
        {nodes.kind === 'ok' ? (
          <div className="space-y-2">
            {(['occurred', 'planned'] as const).map((occurrence) => {
              const groupNodes = visibleNodePage.filter((node) => node.occurrence === occurrence);
              const groupLabel = occurrence === 'occurred' ? '已发生' : '计划中';
              return (
                <section key={occurrence} aria-label={occurrence === 'occurred' ? '已发生进展' : '计划中进展'}>
                  <h4 className="mb-1 text-[11px] font-medium text-ink-2">
                    {occurrence === 'occurred' ? '已发生进展' : '计划中，尚未发生'}
                  </h4>
                  {groupNodes.length === 0 ? (
              <p className="text-[11px] text-ink-3">
                {chapterFilter
                  ? nodes.hasMore
                    ? `当前已读取进展中暂无${groupLabel}项；还有后续进展未读取。`
                  : pendingLinkedEventIds.length > 0 || nodesWithoutKnownPosition > 0
                    ? `当前已读取进展中暂无${groupLabel}项；仍有未定位或正在读取的进展。`
                    : `本章暂无${groupLabel}进展。`
                  : `暂无${groupLabel}进展。`}
                    </p>
                  ) : null}
                  <ol className="space-y-1">
            {groupNodes.map((node) => {
              const event = node.event_id ? eventsById.get(node.event_id) : undefined;
              const position = node.position_id ? positionsById.get(node.position_id) : undefined;
              const eventPosition = !position && event?.position_id ? positionsById.get(event.position_id) : undefined;
              const resolvedPosition = position ?? eventPosition;
              const chapter = resolvedPosition?.chapter_id ? chaptersById.get(resolvedPosition.chapter_id) : undefined;
              return (
                <li key={node.id} className="rounded-md border border-line bg-surface p-2 text-[11px]" data-story-result-card>
                  <p className="font-medium">{STAGE_LABELS[node.stage]} · {occurrenceLabel(node.occurrence)}</p>
                  <p className="mt-1 break-words text-ink-2">
                    关联事件：{event ? (
                      <button
                        type="button"
                        className="font-medium underline-offset-2 hover:underline focus-visible:underline"
                        aria-label={`在项目事件中查看 ${event.title}`}
                        data-story-focus-event={event.id}
                        data-story-focus-event-source="node"
                        onClick={() => onOpenEvent(event.id)}
                      >
                        {event.title}
                      </button>
                    ) : node.event_id || '未关联'}
                    {' · '}章节：{chapter?.title ?? (resolvedPosition?.chapter_id || '未绑定章节')}
                    {' · '}故事时点（故事内顺序）：{resolvedPosition?.label ?? (node.position_id || event?.position_id || '未标')}
                  </p>
                  {node.note ? <p className="mt-1 break-words">{node.note}</p> : null}
                  {node.evidence.length > 0 ? (
                    <StoryEvidenceList
                      projectId={projectId}
                      evidence={node.evidence}
                      chapters={chapters.kind === 'ok' ? chapters.rows : null}
                      chaptersLoading={chapters.kind === 'loading'}
                      chaptersError={chapters.kind === 'failed' ? '章节列表读取失败' : null}
                      onOpenEvidence={onOpenEvidence}
                    />
                  ) : null}
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`编辑进展项 ${node.id}`}
                      disabled={saving || nodeNeedsReconcile}
                      onClick={() => editNode(node)}
                    >
                      编辑进展
                    </Button>
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`移除进展项 ${node.id}`}
                      disabled={saving || nodeNeedsReconcile}
                      onClick={() => {
                        resetNodeForm();
                        setRemovingNodeId(node.id);
                        setRemoveNodeMessage('');
                      }}
                    >
                      移除进展
                    </Button>
                  </div>
                  {removingNodeId === node.id ? (
                    <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                      <label className="grid gap-1 text-ink-2">
                        移除进展提交说明（Story Commit）
                        <input
                          aria-label="进展移除提交说明"
                          className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
                          value={removeNodeMessage}
                          onChange={(input) => setRemoveNodeMessage(input.target.value)}
                        />
                      </label>
                      <Button
                        size="sm"
                        disabled={saving || nodeNeedsReconcile || !removeNodeMessage.trim()}
                        onClick={() => void removeNode(node)}
                      >
                        {saving ? '正在移除…' : '确认移除进展'}
                      </Button>
                      <Button size="sm" variant="ghost" disabled={saving} onClick={() => setRemovingNodeId(null)}>
                        取消移除
                      </Button>
                    </div>
                  ) : null}
                </li>
              );
            })}
                  </ol>
                </section>
              );
            })}
          </div>
        ) : null}
        {nodes.kind === 'ok' ? <StoryResultPagination
          label="进展"
          start={nodePageStart}
          count={visibleNodes.length}
          pageSize={THREAD_CHILD_RESULT_PAGE_SIZE}
          hasMore={nodes.hasMore}
          loading={loadingMoreNodes}
          onPageStartChange={setNodePageStart}
          onLoadMore={loadNextNodePage}
        /> : null}
        {events.kind === 'failed' ? <p role="status" className="text-[11px] text-ink-3">事件选项读不到：{events.detail}。仍可登记未关联事件的进展。</p> : null}
        {positions.kind === 'failed' ? <p role="status" className="text-[11px] text-ink-3">故事位置选项读不到：{positions.detail}。仍可登记未标故事时点的进展。</p> : null}
        <div className="flex flex-wrap gap-2">
          {events.kind === 'ok' && events.hasMore ? (
            <Button size="xs" variant="ghost" disabled={loadingMoreEvents} onClick={() => void loadMoreEvents()}>
              {loadingMoreEvents ? '正在读取…' : '加载更多事件'}
            </Button>
          ) : null}
          {positions.kind === 'ok' && positions.hasMore ? (
            <Button size="xs" variant="ghost" disabled={loadingMorePositions} onClick={() => void loadMorePositions()}>
              {loadingMorePositions ? '正在读取…' : '加载更多故事位置'}
            </Button>
          ) : null}
        </div>
        <section className="rounded-md border border-line p-2" aria-label="本线事件卡片">
          {nodes.kind === 'ok' ? (
            linkedEventIds.length > 0 ? (
              <>
              <ul className="space-y-1" aria-label="当前故事线事件卡片">
                {linkedEventIds.slice(eventCardPageStart, eventCardPageStart + THREAD_CHILD_RESULT_PAGE_SIZE).map((eventId) => {
                  const event = eventsById.get(eventId);
                  if (!event) {
                    const pending = pendingLinkedEventIds.includes(eventId);
                    return (
                      <li key={eventId} className="rounded-md bg-inset p-2 text-[11px] text-ink-3" data-story-result-card>
                        {pending ? '正在读取关联事件：' : '关联事件详情读不到：'}{eventId}
                      </li>
                    );
                  }
                  const position = event.position_id ? positionsById.get(event.position_id) : undefined;
                  const chapter = position?.chapter_id ? chaptersById.get(position.chapter_id) : undefined;
                  return (
                    <li key={event.id} className="rounded-md bg-inset p-2 text-[11px]" data-story-result-card>
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        <span className="min-w-0 flex-1 break-words font-medium" title={event.title}>
                          {event.title} · {event.occurrence === 'planned' ? '计划中，尚未发生' : '已发生'}
                        </span>
                        <span className="min-w-0 text-ink-3">
                          章节：{chapter?.title ?? (position?.chapter_id || '未绑定章节')}
                        </span>
                        <span className="min-w-0 text-ink-3">
                          故事时点（故事内顺序）：{position?.label ?? event.position_id ?? '未标'}
                        </span>
                        <Button
                          size="xs"
                          variant="quiet"
                          aria-label={`在项目事件中查看 ${event.title}`}
                          data-story-focus-event={event.id}
                          data-story-focus-event-source="event-card"
                          onClick={() => onOpenEvent(event.id)}
                        >
                          查看事件
                        </Button>
                      </div>
                      {event.summary ? <p className="mt-1 break-words text-ink-2">{event.summary}</p> : null}
                      {event.evidence.length > 0 ? (
                        <StoryEvidenceList
                          projectId={projectId}
                          evidence={event.evidence}
                          chapters={chapters.kind === 'ok' ? chapters.rows : null}
                          chaptersLoading={chapters.kind === 'loading'}
                          chaptersError={chapters.kind === 'failed' ? '章节列表读取失败' : null}
                          onOpenEvidence={onOpenEvidence}
                        />
                      ) : <p className="mt-1 text-[11px] text-ink-3">暂无登记的原文证据。</p>}
                    </li>
                  );
                })}
              </ul>
              <StoryResultPagination
                label="本线事件"
                start={eventCardPageStart}
                count={linkedEventIds.length}
                pageSize={THREAD_CHILD_RESULT_PAGE_SIZE}
                hasMore={false}
                onPageStartChange={setEventCardPageStart}
                onLoadMore={async () => null}
              />
              </>
            ) : <p className="text-[11px] text-ink-3">当前故事线还没有关联事件。</p>
          ) : <p className="text-[11px] text-ink-3">读取当前故事线的事件引用中…</p>}
        </section>
        <div className="grid gap-2 rounded-md bg-inset p-2 sm:grid-cols-2">
          <label className="grid gap-1 text-[11px] text-ink-2">
            进展阶段
            <select
              aria-label="进展阶段"
              className="rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.stage}
              onChange={(event) => setForm((current) => ({ ...current, stage: event.target.value as (typeof THREAD_NODE_STAGES)[number] }))}
            >
              {THREAD_NODE_STAGES.map((stage) => <option key={stage} value={stage}>{STAGE_LABELS[stage]}</option>)}
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2">
            关联事件（可选）
            <select
              aria-label="关联事件"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.eventId}
              disabled={events.kind !== 'ok'}
              onChange={(event) => setForm((current) => ({ ...current, eventId: event.target.value }))}
            >
              <option value="">不关联现有事件</option>
              {eventChoices.map((event) => (
                <option key={event.id} value={event.id}>
                  {event.title} · {event.occurrence === 'planned' ? '计划中' : '已发生'}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2">
            故事位置（故事内顺序，可选）
            <select
              aria-label="进展故事时点"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.positionId}
              disabled={positions.kind !== 'ok'}
              onChange={(event) => setForm((current) => ({ ...current, positionId: event.target.value }))}
            >
              <option value="">未标位置</option>
              {(positions.kind === 'ok' ? positions.rows : []).map((position) => (
                <option key={position.id} value={position.id}>{position.label}</option>
              ))}
            </select>
          </label>
          {selectedEvent ? (
            <p className="self-end pb-1 text-[11px] text-ink-3">
              这条进展将跟随事件记为“{selectedEvent.occurrence === 'planned' ? '计划中，尚未发生' : '已发生'}”。
            </p>
          ) : (
            <label className="grid gap-1 text-[11px] text-ink-2">
              是否已经发生
              <select
                aria-label="进展发生状态"
                className="rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
                value={form.occurrence}
                onChange={(event) => setForm((current) => ({ ...current, occurrence: event.target.value as 'occurred' | 'planned' }))}
              >
                <option value="occurred">已发生</option>
                <option value="planned">计划中，尚未发生</option>
              </select>
            </label>
          )}
          <label className="grid gap-1 text-[11px] text-ink-2 sm:col-span-2">
            进展说明
            <textarea
              aria-label="进展说明"
              className="min-h-14 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.note}
              onChange={(event) => setForm((current) => ({ ...current, note: event.target.value }))}
            />
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2 sm:col-span-2">
            {editingNodeId ? '本次进展修改说明（Story Commit）' : '本次进展提交说明（Story Commit）'}
            <textarea
              aria-label="进展提交说明"
              className="min-h-12 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.message}
              onChange={(event) => setForm((current) => ({ ...current, message: event.target.value }))}
            />
          </label>
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button size="sm" disabled={saving || nodeNeedsReconcile || nodes.kind !== 'ok' || !form.message.trim()} onClick={() => void saveNode()}>
              {saving ? '正在保存…' : editingNodeId ? '保存进展' : '登记进展'}
            </Button>
            {editingNodeId ? (
              <Button size="sm" variant="ghost" disabled={saving} onClick={resetNodeForm}>取消编辑进展</Button>
            ) : null}
            {notice ? <span role="status" className="text-[11px] text-ink-2">{notice}</span> : null}
          </div>
        </div>
      </div> : null}
    </section>
  );
}
