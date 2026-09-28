import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  createStoryEvent,
  createThreadNode,
  deleteThreadNode,
  deleteStoryEvent,
  fetchStoryEvents,
  fetchStoryPositions,
  fetchThreadNodes,
  patchStoryEvent,
  patchThreadNode,
  THREAD_NODE_STAGES,
  type StoryEventRow,
  type StoryPositionRow,
  type StoryThreadNodeRow,
} from '../../services/story';

type LoadState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[] }
  | { kind: 'failed'; detail: string };

const STAGE_LABELS: Record<(typeof THREAD_NODE_STAGES)[number], string> = {
  plant: '埋设',
  progress: '推进',
  payoff: '兑现',
};

function failureText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unknown-outcome') return `登记结果未知（${result.detail ?? '连接中断'}）`;
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'not-found') return '这条记录已经不存在';
  if (result.kind === 'refused') return result.message ?? '服务端拒绝了这次登记';
  if (result.kind === 'failed') return result.detail ?? '未知错误';
  return '未知错误';
}

function evidenceText(value: unknown): string {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return '';
  const item = value as Record<string, unknown>;
  return [item.source, item.locator, item.quote]
    .filter((part): part is string => typeof part === 'string' && Boolean(part.trim()))
    .join(' · ');
}

function evidenceRows(values: unknown[]): string[] {
  return values.map(evidenceText).filter(Boolean);
}

function occurrenceLabel(occurrence: StoryThreadNodeRow['occurrence']): string {
  return occurrence === 'planned' ? '计划中，尚未发生' : '已发生';
}

export function StoryThreadNodesPanel({
  projectId,
  threadId,
  refreshToken,
}: {
  projectId: string;
  threadId: string;
  refreshToken: number;
}) {
  const [expanded, setExpanded] = useState(false);
  const [nodes, setNodes] = useState<LoadState<StoryThreadNodeRow>>({ kind: 'idle' });
  const [events, setEvents] = useState<LoadState<StoryEventRow>>({ kind: 'idle' });
  const [positions, setPositions] = useState<LoadState<StoryPositionRow>>({ kind: 'idle' });
  const [form, setForm] = useState({
    stage: 'plant' as (typeof THREAD_NODE_STAGES)[number],
    eventId: '', positionId: '', occurrence: 'occurred' as 'occurred' | 'planned', note: '', message: '',
  });
  const [eventFormOpen, setEventFormOpen] = useState(false);
  const [editingNodeId, setEditingNodeId] = useState<string | null>(null);
  const [removingNodeId, setRemovingNodeId] = useState<string | null>(null);
  const [removeNodeMessage, setRemoveNodeMessage] = useState('');
  const [editingEventId, setEditingEventId] = useState<string | null>(null);
  const [removingEventId, setRemovingEventId] = useState<string | null>(null);
  const [removeMessage, setRemoveMessage] = useState('');
  const [eventForm, setEventForm] = useState({
    title: '', summary: '', positionId: '', occurrence: 'planned' as 'occurred' | 'planned', message: '',
  });
  const [saving, setSaving] = useState(false);
  const [savingEvent, setSavingEvent] = useState(false);
  const [nodeNeedsReconcile, setNodeNeedsReconcile] = useState(false);
  const [eventNeedsReconcile, setEventNeedsReconcile] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const requestId = useRef(0);

  useEffect(() => {
    requestId.current += 1;
    setExpanded(false);
    setNodes({ kind: 'idle' });
    setEvents({ kind: 'idle' });
    setPositions({ kind: 'idle' });
    setNotice(null);
    setEditingNodeId(null);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    setForm({ stage: 'plant', eventId: '', positionId: '', occurrence: 'occurred', note: '', message: '' });
    setEventFormOpen(false);
    setEditingEventId(null);
    setRemovingEventId(null);
    setRemoveMessage('');
    setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
    setNodeNeedsReconcile(false);
    setEventNeedsReconcile(false);
    return () => { requestId.current += 1; };
  }, [projectId, threadId, refreshToken]);

  const load = (options: { keepNotice?: boolean } = {}) => {
    const id = ++requestId.current;
    if (!options.keepNotice) setNotice(null);
    setNodes({ kind: 'loading' });
    setEvents({ kind: 'loading' });
    setPositions({ kind: 'loading' });
    void Promise.all([
      fetchThreadNodes(projectId, threadId),
      fetchStoryEvents(projectId),
      fetchStoryPositions(projectId),
    ]).then(([nodeResult, eventResult, positionResult]) => {
      if (requestId.current !== id) return;
      setNodes(nodeResult.kind === 'ok'
        ? { kind: 'ok', rows: nodeResult.nodes }
        : { kind: 'failed', detail: failureText(nodeResult) });
      if (nodeResult.kind === 'ok') setNodeNeedsReconcile(false);
      setEvents(eventResult.kind === 'ok'
        ? { kind: 'ok', rows: eventResult.events }
        : { kind: 'failed', detail: failureText(eventResult) });
      setPositions(positionResult.kind === 'ok'
        ? { kind: 'ok', rows: positionResult.positions }
        : { kind: 'failed', detail: failureText(positionResult) });
      if (eventResult.kind === 'ok') setEventNeedsReconcile(false);
    });
  };

  const toggle = () => {
    if (expanded) {
      setExpanded(false);
      return;
    }
    setExpanded(true);
    if (nodes.kind === 'idle') load();
  };

  const selectedEvent = events.kind === 'ok'
    ? events.rows.find((event) => event.id === form.eventId)
    : undefined;
  const eventsById = new Map((events.kind === 'ok' ? events.rows : []).map((event) => [event.id, event]));
  const positionsById = new Map((positions.kind === 'ok' ? positions.rows : []).map((position) => [position.id, position]));

  const resetNodeForm = () => {
    setEditingNodeId(null);
    setForm({ stage: 'plant', eventId: '', positionId: '', occurrence: 'occurred', note: '', message: '' });
  };

  const saveNode = async () => {
    if (!form.message.trim() || saving || nodeNeedsReconcile || nodes.kind !== 'ok') return;
    const existing = editingNodeId ? nodes.rows.find((node) => node.id === editingNodeId) : undefined;
    if (editingNodeId && !existing) {
      setNotice('这条节点已不在当前列表；请重新读取后再编辑。');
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
        ? `节点${existing ? '编辑' : '登记'}结果未知。请重新读取节点核对，再决定是否重试。`
        : `故事线节点未${existing ? '保存' : '登记'}：${failureText(result)}`);
      return;
    }
    setNodes((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: existing
          ? current.rows.map((node) => node.id === result.row.id ? result.row : node)
          : [...current.rows, result.row],
      }
      : current);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    resetNodeForm();
    setNotice(`故事线节点${existing ? '已更新' : '已登记'}；Story Commit ${result.storyCommit.id}。`);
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
        ? '节点移除结果未知。请重新读取节点核对，再决定是否重试。'
        : `节点未移除：${failureText(result)}`);
      return;
    }
    setNodes((current) => current.kind === 'ok'
      ? { kind: 'ok', rows: current.rows.filter((item) => item.id !== node.id) }
      : current);
    setRemovingNodeId(null);
    setRemoveNodeMessage('');
    if (editingNodeId === node.id) resetNodeForm();
    setNotice(`故事线节点已移除；Story Commit ${result.storyCommit.id}。`);
  };

  const saveEvent = async () => {
    if (!eventForm.title.trim() || !eventForm.message.trim() || savingEvent || events.kind !== 'ok' || eventNeedsReconcile) return;
    const existing = editingEventId ? events.rows.find((event) => event.id === editingEventId) : undefined;
    if (editingEventId && !existing) {
      setNotice('这条事件已不在当前列表；请重新读取后再编辑。');
      return;
    }
    setSavingEvent(true);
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
    setSavingEvent(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setEventNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? '事件写入结果未知。请重新读取事件后核对，再决定是否重试。'
        : `事件未保存：${failureText(result)}`);
      return;
    }
    setEvents((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: existing
          ? current.rows.map((event) => event.id === result.row.id ? result.row : event)
          : [...current.rows, result.row],
      }
      : current);
    if (!existing) setForm((current) => ({ ...current, eventId: result.row.id }));
    setEventFormOpen(false);
    setEditingEventId(null);
    setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
    load({ keepNotice: true });
    setNotice(`事件${existing ? '已更新' : '已登记'}；Story Commit ${result.storyCommit.id}。事件可由多条故事线引用，未自动登记节点。`);
  };

  const editEvent = (event: StoryEventRow) => {
    setEditingEventId(event.id);
    setRemovingEventId(null);
    setRemoveMessage('');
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
    if (!removeMessage.trim() || savingEvent || eventNeedsReconcile) return;
    setSavingEvent(true);
    setNotice(null);
    const result = await deleteStoryEvent(
      projectId, event.id, event.revision_id, event.updated_at, removeMessage.trim(),
    );
    setSavingEvent(false);
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown-outcome') setEventNeedsReconcile(true);
      setNotice(result.kind === 'unknown-outcome'
        ? '事件移除结果未知。请重新读取事件后核对，再决定是否重试。'
        : `事件未移除：${failureText(result)}`);
      return;
    }
    setEvents((current) => current.kind === 'ok'
      ? { kind: 'ok', rows: current.rows.filter((item) => item.id !== event.id) }
      : current);
    setForm((current) => current.eventId === event.id ? { ...current, eventId: '' } : current);
    setRemovingEventId(null);
    setRemoveMessage('');
    setEditingEventId(null);
    setEventFormOpen(false);
    setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
    load({ keepNotice: true });
    setNotice(`事件已移除；Story Commit ${result.storyCommit.id}。引用它的故事线节点已从该事件解除关联。`);
  };

  return (
    <section className="mt-2 border-t border-line pt-2" aria-label="故事线节点">
      <Button
        size="xs"
        variant="quiet"
        aria-expanded={expanded}
        aria-controls={`thread-nodes-${threadId}`}
        onClick={toggle}
      >
        {expanded ? '收起节点' : '查看节点'}
      </Button>
      <div id={`thread-nodes-${threadId}`} hidden={!expanded} className="mt-2 space-y-2">
        <Button size="xs" variant="quiet" disabled={saving || savingEvent} onClick={() => load()}>
          重新读取节点与选项
        </Button>
        {nodeNeedsReconcile ? (
          <p role="status" className="text-[11px] text-red">上次节点写入的结果未知。完成重新读取前不能再次更改节点。</p>
        ) : null}
        {nodes.kind === 'loading' ? <p role="status" className="text-[11px] text-ink-3">读取故事线节点中…</p> : null}
        {nodes.kind === 'failed' ? <p role="status" className="text-[11px] text-red">节点读不到：{nodes.detail}</p> : null}
        {nodes.kind === 'ok' && nodes.rows.length === 0 ? <p className="text-[11px] text-ink-3">这条故事线还没有节点。</p> : null}
        {nodes.kind === 'ok' ? (
          <ol className="space-y-1">
            {nodes.rows.map((node) => {
              const event = node.event_id ? eventsById.get(node.event_id) : undefined;
              const position = node.position_id ? positionsById.get(node.position_id) : undefined;
              const evidence = evidenceRows(node.evidence);
              return (
                <li key={node.id} className="rounded-md border border-line bg-surface p-2 text-[11px]">
                  <p className="font-medium">{STAGE_LABELS[node.stage]} · {occurrenceLabel(node.occurrence)}</p>
                  <p className="mt-1 break-words text-ink-2">
                    关联事件：{event?.title ?? (node.event_id || '未关联')}
                    {' · '}故事位置（故事内顺序）：{position?.label ?? (node.position_id || '未标')}
                  </p>
                  {node.note ? <p className="mt-1 break-words">{node.note}</p> : null}
                  {evidence.length ? (
                    <ul className="mt-1 space-y-0.5 text-ink-3">
                      {evidence.map((item, index) => <li key={`${node.id}:${index}`}>{item}</li>)}
                    </ul>
                  ) : null}
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`编辑节点 ${node.id}`}
                      disabled={saving || nodeNeedsReconcile}
                      onClick={() => editNode(node)}
                    >
                      编辑节点
                    </Button>
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`移除节点 ${node.id}`}
                      disabled={saving || nodeNeedsReconcile}
                      onClick={() => {
                        resetNodeForm();
                        setRemovingNodeId(node.id);
                        setRemoveNodeMessage('');
                      }}
                    >
                      移除节点
                    </Button>
                  </div>
                  {removingNodeId === node.id ? (
                    <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                      <label className="grid gap-1 text-ink-2">
                        移除节点提交说明（Story Commit）
                        <input
                          aria-label="节点移除提交说明"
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
                        {saving ? '正在移除…' : '确认移除节点'}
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
        ) : null}
        {events.kind === 'failed' ? <p role="status" className="text-[11px] text-ink-3">事件选项读不到：{events.detail}。仍可登记未关联事件的节点。</p> : null}
        {positions.kind === 'failed' ? <p role="status" className="text-[11px] text-ink-3">故事位置选项读不到：{positions.detail}。仍可登记未标位置的节点。</p> : null}
        <section className="rounded-md border border-line p-2" aria-label="独立事件维护">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="xs"
              variant="quiet"
              aria-expanded={eventFormOpen}
              onClick={() => {
                if (eventFormOpen) {
                  setEventFormOpen(false);
                  setEditingEventId(null);
                  setEventForm({ title: '', summary: '', positionId: '', occurrence: 'planned', message: '' });
                } else {
                  setEventFormOpen(true);
                }
              }}
            >
              {eventFormOpen ? (editingEventId ? '取消编辑事件' : '收起事件登记') : '新增独立事件'}
            </Button>
            <span className="text-[11px] text-ink-3">事件可供多条故事线引用；登记事件不会自动创建节点。</span>
          </div>
          {eventNeedsReconcile ? (
            <p role="status" className="mt-2 text-[11px] text-red">上次事件写入的结果未知。完成“重新读取节点与选项”前不能再次更改。</p>
          ) : null}
          {events.kind === 'ok' ? (
            <ul className="mt-2 max-h-48 space-y-1 overflow-auto" aria-label="同项目事件列表">
              {events.rows.map((event) => (
                <li key={event.id} className="rounded-md bg-inset p-2 text-[11px]">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <span className="min-w-0 flex-1 break-words font-medium" title={event.title}>
                      {event.title} · {event.occurrence === 'planned' ? '计划中，尚未发生' : '已发生'}
                    </span>
                    <span className="min-w-0 text-ink-3">
                      {positionsById.get(event.position_id ?? '')?.label ?? event.position_id ?? '未标故事位置'}
                    </span>
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`编辑事件 ${event.title}`}
                      disabled={savingEvent || eventNeedsReconcile}
                      onClick={() => editEvent(event)}
                    >
                      编辑
                    </Button>
                    <Button
                      size="xs"
                      variant="quiet"
                      aria-label={`移除事件 ${event.title}`}
                      disabled={savingEvent || eventNeedsReconcile}
                      onClick={() => {
                        setEditingEventId(null);
                        setEventFormOpen(false);
                        setRemovingEventId(event.id);
                        setRemoveMessage('');
                      }}
                    >
                      移除
                    </Button>
                  </div>
                  {event.summary ? <p className="mt-1 break-words text-ink-2">{event.summary}</p> : null}
                  {removingEventId === event.id ? (
                    <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                      <label className="grid gap-1 text-ink-2">
                        移除提交说明（Story Commit）
                        <input
                          aria-label="事件移除提交说明"
                          className="min-w-0 rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
                          value={removeMessage}
                          onChange={(input) => setRemoveMessage(input.target.value)}
                        />
                      </label>
                      <Button
                        size="sm"
                        disabled={savingEvent || eventNeedsReconcile || !removeMessage.trim()}
                        onClick={() => void removeEvent(event)}
                      >
                        {savingEvent ? '正在移除…' : `确认移除事件 ${event.title}`}
                      </Button>
                      <Button size="sm" variant="ghost" disabled={savingEvent} onClick={() => setRemovingEventId(null)}>
                        取消移除
                      </Button>
                    </div>
                  ) : null}
                </li>
              ))}
              {events.rows.length === 0 ? <li className="text-ink-3">同项目还没有事件。</li> : null}
            </ul>
          ) : null}
          {eventFormOpen ? (
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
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
                故事位置（可选）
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
              <Button
                size="sm"
                disabled={savingEvent || eventNeedsReconcile || events.kind !== 'ok' || !eventForm.title.trim() || !eventForm.message.trim()}
                onClick={() => void saveEvent()}
              >
                {savingEvent ? '正在保存事件…' : editingEventId ? '保存事件' : '登记事件'}
              </Button>
              {editingEventId ? <span className="self-center text-[11px] text-ink-3">更新需匹配当前 revision；发生状态变化会同步节点并轮换节点版本。</span> : null}
            </div>
          ) : null}
        </section>
        <div className="grid gap-2 rounded-md bg-inset p-2 sm:grid-cols-2">
          <label className="grid gap-1 text-[11px] text-ink-2">
            节点阶段
            <select
              aria-label="节点阶段"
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
              {(events.kind === 'ok' ? events.rows : []).map((event) => (
                <option key={event.id} value={event.id}>
                  {event.title} · {event.occurrence === 'planned' ? '计划中' : '已发生'}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2">
            故事位置（故事内顺序，可选）
            <select
              aria-label="节点故事位置"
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
              此节点将跟随事件记为“{selectedEvent.occurrence === 'planned' ? '计划中，尚未发生' : '已发生'}”。
            </p>
          ) : (
            <label className="grid gap-1 text-[11px] text-ink-2">
              是否已经发生
              <select
                aria-label="节点发生状态"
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
            节点说明
            <textarea
              aria-label="节点说明"
              className="min-h-14 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.note}
              onChange={(event) => setForm((current) => ({ ...current, note: event.target.value }))}
            />
          </label>
          <label className="grid gap-1 text-[11px] text-ink-2 sm:col-span-2">
            {editingNodeId ? '本次节点修改说明（Story Commit）' : '本次节点提交说明（Story Commit）'}
            <textarea
              aria-label="节点提交说明"
              className="min-h-12 resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
              value={form.message}
              onChange={(event) => setForm((current) => ({ ...current, message: event.target.value }))}
            />
          </label>
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button size="sm" disabled={saving || nodeNeedsReconcile || nodes.kind !== 'ok' || !form.message.trim()} onClick={() => void saveNode()}>
              {saving ? '正在保存…' : editingNodeId ? '保存节点' : '登记节点'}
            </Button>
            {editingNodeId ? (
              <Button size="sm" variant="ghost" disabled={saving} onClick={resetNodeForm}>取消编辑节点</Button>
            ) : null}
            {notice ? <span role="status" className="text-[11px] text-ink-2">{notice}</span> : null}
          </div>
        </div>
      </div>
    </section>
  );
}
