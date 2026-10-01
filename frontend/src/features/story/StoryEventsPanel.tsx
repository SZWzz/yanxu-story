import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  createStoryEvent,
  deleteStoryEvent,
  fetchChapters,
  fetchStoryEvents,
  fetchStoryEvent,
  fetchStoryPositions,
  patchStoryEvent,
  type StoryChapterRow,
  type StoryEventRow,
  type StoryPositionRow,
} from '../../services/story';
import type { EvidenceSelection } from '../../state/documents';
import { StoryEvidenceList } from './StoryEvidenceList';
import { StoryResultPagination, STORY_RESULT_CARD_LIMIT } from './StoryResultPagination';

type LoadState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[]; hasMore: boolean; offset: number }
  | { kind: 'failed'; detail: string };

function failureText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unknown-outcome') return `写入结果未知（${result.detail ?? '连接中断'}）`;
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'not-found') return '这条记录已经不存在';
  if (result.kind === 'refused') return result.message ?? '服务端拒绝了这次操作';
  if (result.kind === 'failed') return result.detail ?? '未知错误';
  return '未知错误';
}

export function StoryEventsPanel({
  projectId,
  focusEventId,
  onBack,
  onChanged,
  onOpenEvidence,
}: {
  projectId: string;
  focusEventId: string | null;
  onBack: () => void;
  onChanged: () => void;
  onOpenEvidence: (path: string, selection: EvidenceSelection) => void;
}) {
  const [events, setEvents] = useState<LoadState<StoryEventRow>>({ kind: 'idle' });
  const [positions, setPositions] = useState<LoadState<StoryPositionRow>>({ kind: 'idle' });
  const [chapters, setChapters] = useState<LoadState<StoryChapterRow>>({ kind: 'idle' });
  const [selectedEventId, setSelectedEventId] = useState<string | null>(focusEventId);
  const [eventFormOpen, setEventFormOpen] = useState(false);
  const [editingEventId, setEditingEventId] = useState<string | null>(null);
  const [removingEventId, setRemovingEventId] = useState<string | null>(null);
  const [removeMessage, setRemoveMessage] = useState('');
  const [eventForm, setEventForm] = useState({
    title: '', summary: '', positionId: '', occurrence: 'planned' as 'occurred' | 'planned', message: '',
  });
  const [saving, setSaving] = useState(false);
  const [loadingMoreEvents, setLoadingMoreEvents] = useState(false);
  const [eventPageStart, setEventPageStart] = useState(0);
  const [loadingMorePositions, setLoadingMorePositions] = useState(false);
  const [needsReconcile, setNeedsReconcile] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const requestId = useRef(0);
  const eventPageRequestId = useRef(0);
  const positionPageRequestId = useRef(0);
  const panelRef = useRef<HTMLElement | null>(null);
  const eventTitleButtons = useRef(new Map<string, HTMLButtonElement>());
  const focusEventAfterLoad = useRef<string | null>(null);

  const load = async (eventToFocus: string | null = focusEventId) => {
    const request = ++requestId.current;
    focusEventAfterLoad.current = eventToFocus;
    setNotice(null);
    setEvents({ kind: 'loading' });
    setEventPageStart(0);
    setPositions({ kind: 'loading' });
    setChapters({ kind: 'loading' });
    setLoadingMoreEvents(false);
    setLoadingMorePositions(false);
    const [eventResult, positionResult, chapterResult] = await Promise.all([
      fetchStoryEvents(projectId),
      fetchStoryPositions(projectId),
      fetchChapters(projectId),
    ]);
    if (requestId.current !== request) return;
    setEvents(eventResult.kind === 'ok'
      ? { kind: 'ok', rows: eventResult.events, hasMore: eventResult.hasMore ?? false, offset: eventResult.events.length }
      : { kind: 'failed', detail: failureText(eventResult) });
    setPositions(positionResult.kind === 'ok'
      ? { kind: 'ok', rows: positionResult.positions, hasMore: positionResult.hasMore ?? false, offset: positionResult.positions.length }
      : { kind: 'failed', detail: failureText(positionResult) });
    setChapters(chapterResult.kind === 'ok'
      ? { kind: 'ok', rows: chapterResult.chapters, hasMore: false, offset: chapterResult.chapters.length }
      : { kind: 'failed', detail: failureText(chapterResult) });
    if (eventResult.kind === 'ok') {
      setNeedsReconcile(false);
      if (eventToFocus) {
        setSelectedEventId(eventToFocus);
        if (!eventResult.events.some((event) => event.id === eventToFocus)) {
          const exact = await fetchStoryEvent(projectId, eventToFocus);
          if (requestId.current !== request) return;
          if (exact.kind === 'ok' && exact.event.project_id === projectId) {
            if (!eventResult.events.some((event) => event.id === exact.event.id)) {
              setEventPageStart(Math.floor(eventResult.events.length / STORY_RESULT_CARD_LIMIT) * STORY_RESULT_CARD_LIMIT);
            }
            setEvents((current) => current.kind === 'ok'
              ? {
                ...current,
                rows: current.rows.some((event) => event.id === exact.event.id)
                  ? current.rows
                  : [...current.rows, exact.event],
              }
              : current);
          } else {
            setSelectedEventId(null);
            focusEventAfterLoad.current = null;
            setNotice(`关联事件读不到：${failureText(exact)}。`);
          }
        }
      } else {
        setSelectedEventId(null);
        focusEventAfterLoad.current = null;
      }
    } else if (eventToFocus) {
      setSelectedEventId(null);
      focusEventAfterLoad.current = null;
    }
  };

  useEffect(() => {
    void load(focusEventId);
    panelRef.current?.focus();
    return () => { requestId.current += 1; };
  }, [projectId, focusEventId]);

  useEffect(() => {
    const focusId = focusEventAfterLoad.current;
    if (!focusId || events.kind !== 'ok' || !events.rows.some((event) => event.id === focusId)) return;
    const button = eventTitleButtons.current.get(focusId);
    if (!button) return;
    focusEventAfterLoad.current = null;
    button.scrollIntoView?.({ block: 'nearest' });
    button.focus();
  }, [events]);

  const eventsById = new Map((events.kind === 'ok' ? events.rows : []).map((event) => [event.id, event]));
  const positionsById = new Map((positions.kind === 'ok' ? positions.rows : []).map((position) => [position.id, position]));
  const chaptersById = new Map((chapters.kind === 'ok' ? chapters.rows : []).map((chapter) => [chapter.id, chapter]));
  const selectedEvent = selectedEventId ? eventsById.get(selectedEventId) : undefined;

  const loadMoreEvents = async (): Promise<number | null> => {
    if (events.kind !== 'ok' || !events.hasMore || loadingMoreEvents) return null;
    const nextStart = events.rows.length;
    const generation = requestId.current;
    const pageRequest = ++eventPageRequestId.current;
    setLoadingMoreEvents(true);
    const result = await fetchStoryEvents(projectId, { limit: 50, offset: events.offset });
    if (requestId.current !== generation || eventPageRequestId.current !== pageRequest) return null;
    setLoadingMoreEvents(false);
    if (result.kind !== 'ok') {
      setNotice(`后续事件读不到：${failureText(result)}`);
      return null;
    }
    setEvents((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.events.filter((event) => !current.rows.some((item) => item.id === event.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.events.length,
      }
      : current);
    return result.events.length > 0 ? nextStart : null;
  };

  const loadMorePositions = async () => {
    if (positions.kind !== 'ok' || !positions.hasMore || loadingMorePositions) return;
    const generation = requestId.current;
    const pageRequest = ++positionPageRequestId.current;
    setLoadingMorePositions(true);
    const result = await fetchStoryPositions(projectId, { limit: 50, offset: positions.offset });
    if (requestId.current !== generation || positionPageRequestId.current !== pageRequest) return;
    setLoadingMorePositions(false);
    if (result.kind !== 'ok') {
      setNotice(`后续故事时点读不到：${failureText(result)}`);
      return;
    }
    setPositions((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.positions.filter((position) => !current.rows.some((item) => item.id === position.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.positions.length,
      }
      : current);
  };

  const resetEventForm = () => {
    setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
    setEditingEventId(null);
  };

  const saveEvent = async () => {
    if (!eventForm.title.trim() || !eventForm.message.trim() || saving || events.kind !== 'ok' || needsReconcile) return;
    const existing = editingEventId ? eventsById.get(editingEventId) : undefined;
    if (editingEventId && !existing) {
      setNotice('这条事件不在当前列表；请重新读取后再编辑。');
      return;
    }
    setSaving(true);
    setNotice(null);
    const result = existing
      ? await patchStoryEvent(projectId, existing.id, {
        title: eventForm.title.trim(),
        summary: eventForm.summary.trim(),
        position_id: eventForm.positionId || null,
        occurrence: eventForm.occurrence,
      }, existing.revision_id, existing.updated_at, eventForm.message.trim())
      : await createStoryEvent(projectId, {
        title: eventForm.title.trim(),
        summary: eventForm.summary.trim(),
        ...(eventForm.positionId ? { positionId: eventForm.positionId } : {}),
        occurrence: eventForm.occurrence,
      }, eventForm.message.trim());
    setSaving(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? '事件写入结果未知。请重新读取事件核对，再决定是否重试。'
        : `事件未保存：${failureText(result)}`);
      return;
    }
    setEvents((current) => current.kind === 'ok'
      ? {
        ...current,
        rows: existing
          ? current.rows.map((event) => event.id === result.row.id ? result.row : event)
          : [...current.rows, result.row],
        offset: existing ? current.offset : current.offset + 1,
      }
      : current);
    setSelectedEventId(result.row.id);
    setRemovingEventId(null);
    setRemoveMessage('');
    setEventFormOpen(false);
    resetEventForm();
    setNotice(`事件${existing ? '已更新' : '已登记'}；Story Commit ${result.storyCommit.id}。事件可供多条故事线引用，不会自动生成进展。`);
    onChanged();
  };

  const editEvent = (event: StoryEventRow) => {
    setSelectedEventId(event.id);
    setRemovingEventId(null);
    setRemoveMessage('');
    setEditingEventId(event.id);
    setEventForm({
      title: event.title,
      summary: event.summary,
      positionId: event.position_id ?? '',
      occurrence: event.occurrence,
      message: '',
    });
    setEventFormOpen(true);
  };

  const removeEvent = async (event: StoryEventRow) => {
    if (!removeMessage.trim() || saving || needsReconcile) return;
    setSaving(true);
    setNotice(null);
    const result = await deleteStoryEvent(
      projectId, event.id, event.revision_id, event.updated_at, removeMessage.trim(),
    );
    setSaving(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? '事件移除结果未知。请重新读取事件核对，再决定是否重试。'
        : `事件未移除：${failureText(result)}`);
      return;
    }
    setEvents((current) => current.kind === 'ok'
      ? { ...current, rows: current.rows.filter((item) => item.id !== event.id), offset: Math.max(0, current.offset - 1) }
      : current);
    setSelectedEventId((current) => current === event.id ? null : current);
    setRemovingEventId(null);
    setRemoveMessage('');
    if (editingEventId === event.id) {
      setEventFormOpen(false);
      resetEventForm();
    }
    setNotice(`事件已移除；Story Commit ${result.storyCommit.id}。关联进展与该事件解除关联。`);
    onChanged();
  };

  return (
    <section
      ref={panelRef}
      tabIndex={-1}
      className="flex min-h-0 flex-1 flex-col overflow-auto rounded-md border border-line p-3"
      aria-label="项目事件"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="ghost" onClick={onBack}>返回故事线</Button>
        <h3 className="text-sm font-medium">项目事件</h3>
        <Button
          size="sm"
          variant="quiet"
          aria-expanded={eventFormOpen}
          onClick={() => {
            if (eventFormOpen) {
              setEventFormOpen(false);
              resetEventForm();
            } else {
              setEventFormOpen(true);
              setEditingEventId(null);
              setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
            }
          }}
        >
          {eventFormOpen ? (editingEventId ? '取消编辑事件' : '收起事件登记') : '新增项目事件'}
        </Button>
        <Button size="sm" variant="quiet" disabled={saving} onClick={() => void load(selectedEventId)}>
          重新读取事件列表
        </Button>
        <span className="text-[11px] text-ink-3">事件可供多条故事线引用；登记事件不会自动生成进展。</span>
      </div>
      {notice ? <p role="status" className="mt-2 text-[11px] text-ink-2">{notice}</p> : null}
      {needsReconcile ? <p role="status" className="mt-2 text-[11px] text-red">完成重新读取前不能再次写入。</p> : null}
      {chapters.kind === 'failed' ? (
        <p role="status" className="mt-2 text-[11px] text-red">章节来源列表读不到：{chapters.detail}</p>
      ) : null}
      {positions.kind === 'failed' ? (
        <p role="status" className="mt-2 text-[11px] text-red">故事时点读不到：{positions.detail}</p>
      ) : null}
      {eventFormOpen ? (
        <div className="mt-3 grid gap-2 rounded-md bg-inset p-2 sm:grid-cols-2">
          <label className="grid gap-1 text-[11px] text-ink-2">
            事件标题
            <input
              aria-label="事件标题"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={eventForm.title}
              onChange={(event) => setEventForm((current) => ({ ...current, title: event.target.value }))}
            />
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2">
            事件发生状态
            <select
              aria-label="事件发生状态"
              className="rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={eventForm.occurrence}
              onChange={(event) => setEventForm((current) => ({ ...current, occurrence: event.target.value as 'occurred' | 'planned' }))}
            >
              <option value="occurred">已发生</option>
              <option value="planned">计划中，尚未发生</option>
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2 sm:col-span-2">
            事件简介
            <textarea
              aria-label="事件简介"
              className="min-h-12 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={eventForm.summary}
              onChange={(event) => setEventForm((current) => ({ ...current, summary: event.target.value }))}
            />
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2">
            故事时点（故事内顺序，可选）
            <select
              aria-label="事件故事位置"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={eventForm.positionId}
              disabled={positions.kind !== 'ok'}
              onChange={(event) => setEventForm((current) => ({ ...current, positionId: event.target.value }))}
            >
              <option value="">暂不标注</option>
              {(positions.kind === 'ok' ? positions.rows : []).map((position) => (
                <option key={position.id} value={position.id}>{position.label}</option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2 sm:col-span-2">
            {editingEventId ? '本次事件修改说明（Story Commit）' : '本次事件提交说明（Story Commit）'}
            <textarea
              aria-label="事件提交说明"
              className="min-h-12 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={eventForm.message}
              onChange={(event) => setEventForm((current) => ({ ...current, message: event.target.value }))}
            />
          </label>
          {events.kind !== 'ok' ? (
            <p className="text-[11px] text-ink-3 sm:col-span-2">先成功读取同项目事件，再登记；这也用于核对上次写入是否已落库。</p>
          ) : null}
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button
              size="sm"
              disabled={saving || needsReconcile || events.kind !== 'ok' || !eventForm.title.trim() || !eventForm.message.trim()}
              onClick={() => void saveEvent()}
            >
              {saving ? '正在保存事件…' : editingEventId ? '保存事件' : '登记事件'}
            </Button>
            {editingEventId ? <span className="self-center text-[11px] text-ink-3">更新需匹配当前版本；发生状态变化会同步相关进展并轮换版本。</span> : null}
          </div>
        </div>
      ) : null}
      {events.kind === 'loading' ? <p role="status" className="mt-3 text-[11px] text-ink-3">读取项目事件中…</p> : null}
      {events.kind === 'failed' ? <p role="status" className="mt-3 text-[11px] text-red">项目事件读不到：{events.detail}</p> : null}
      {events.kind === 'ok' && events.rows.length === 0 ? (
        <p className="mt-3 text-[11px] text-ink-3">项目里还没有事件。</p>
      ) : null}
      {events.kind === 'ok' && events.rows.length > 0 ? (
        <ul className="mt-3 space-y-2" aria-label="项目事件列表">
          {events.rows.slice(eventPageStart, eventPageStart + STORY_RESULT_CARD_LIMIT).map((event) => {
            const position = event.position_id ? positionsById.get(event.position_id) : undefined;
            const chapter = position?.chapter_id ? chaptersById.get(position.chapter_id) : undefined;
            return (
              <li
                key={event.id}
                className={`rounded-md border p-2 text-[11px] ${selectedEventId === event.id ? 'border-line-strong bg-inset' : 'border-line bg-surface'}`}
                data-story-result-card
              >
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  <button
                    ref={(element) => {
                      if (element) eventTitleButtons.current.set(event.id, element);
                      else eventTitleButtons.current.delete(event.id);
                    }}
                    type="button"
                    className="min-w-0 flex-1 break-words text-left font-medium hover:underline focus-visible:underline"
                    aria-label={`查看事件 ${event.title}`}
                    aria-pressed={selectedEventId === event.id}
                    onClick={() => setSelectedEventId(event.id)}
                  >
                    {event.title} · {event.occurrence === 'planned' ? '计划中，尚未发生' : '已发生'}
                  </button>
                  <Button size="xs" variant="quiet" disabled={saving || needsReconcile} onClick={() => editEvent(event)}>
                    编辑事件 {event.title}
                  </Button>
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={saving || needsReconcile}
                    onClick={() => {
                      setSelectedEventId(event.id);
                      setEditingEventId(null);
                      setEventFormOpen(false);
                      setRemovingEventId(event.id);
                      setRemoveMessage('');
                    }}
                  >
                    移除事件 {event.title}
                  </Button>
                </div>
                <p className="mt-1 text-ink-3">
                  章节：{chapter?.title ?? (position?.chapter_id || '未绑定章节')}
                  {' · '}故事时点（故事内顺序）：{position?.label ?? event.position_id ?? '未标'}
                </p>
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
                {removingEventId === event.id ? (
                  <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                    <label className="grid gap-1 text-ink-2">
                      事件移除提交说明（Story Commit）
                      <input
                        aria-label="事件移除提交说明"
                        className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
                        value={removeMessage}
                        onChange={(input) => setRemoveMessage(input.target.value)}
                      />
                    </label>
                    <Button
                      size="sm"
                      disabled={saving || needsReconcile || !removeMessage.trim()}
                      onClick={() => void removeEvent(event)}
                    >
                      {saving ? '正在移除…' : `确认移除事件 ${event.title}`}
                    </Button>
                    <Button size="sm" variant="ghost" disabled={saving} onClick={() => setRemovingEventId(null)}>
                      取消移除
                    </Button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
      {events.kind === 'ok' ? <StoryResultPagination
        label="事件"
        start={eventPageStart}
        count={events.rows.length}
        hasMore={events.hasMore}
        loading={loadingMoreEvents}
        onPageStartChange={setEventPageStart}
        onLoadMore={loadMoreEvents}
      /> : null}
      {positions.kind === 'ok' && positions.hasMore ? (
        <Button size="xs" variant="ghost" className="mt-2 self-start" disabled={loadingMorePositions} onClick={() => void loadMorePositions()}>
          {loadingMorePositions ? '正在读取…' : '加载更多故事时点选项'}
        </Button>
      ) : null}
      {selectedEventId && !selectedEvent && events.kind === 'ok' && events.rows.length > 0 ? (
        <p role="status" className="mt-2 text-[11px] text-ink-3">正在读取所选事件；如果它不在已读列表，将按事件 ID 精确读取。</p>
      ) : null}
      {selectedEvent ? <span className="sr-only" aria-live="polite">当前事件：{selectedEvent.title}</span> : null}
    </section>
  );
}
