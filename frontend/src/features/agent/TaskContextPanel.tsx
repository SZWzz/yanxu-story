import { useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { flattenTree, type DocumentEntry } from '../../domain/tree';
import type { AgentUsageSummary } from '../../domain/agentStream';
import { useAgentStore } from '../../state/agent';
import { useTreeStore } from '../../state/tree';
import {
  acceptAgentTaskDecision,
  acceptAgentTaskSummary,
  createAgentTask,
  createAgentTaskBatch,
  createAgentTaskSummary,
  fetchAgentTaskDecisions,
  fetchAgentTaskBatches,
  fetchAgentTaskSummaries,
  fetchAgentTasks,
  linkAgentTaskSession,
  pauseAgentTaskBatch,
  resumeAgentTaskBatch,
  reviseAgentTaskDecision,
  reviseAgentTaskSummary,
  type AgentTaskDecisionRow,
  type AgentTaskBatchRow,
  type AgentTaskRow,
  type AgentTaskSummaryRow,
} from '../../services/agent';
import { readDocument } from '../../services/documents';

function requestId(): string {
  const random = globalThis.crypto;
  if (random && typeof random.randomUUID === 'function') return random.randomUUID();
  return `task-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

function errorText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '需要登录后才能修改多目标任务';
  if (result.kind === 'not-found') return '任务或来源已不存在，请重新载入';
  if (result.kind === 'conflict') return result.message ?? '内容已变化，请重新载入后检查';
  if (result.kind === 'unknown') return '网络或服务中断，结果未确认。重试会复用同一请求。';
  if (result.kind === 'failed' && result.detail === 'network') return '连接中断，列表读取失败。';
  return result.detail ?? '操作未完成，请重试';
}

type TaskCreateItem = { targetKind: 'document'; targetId: string; baseVersion: string; label: string };
type TaskCreatePayload = { title: string; items: TaskCreateItem[] };
type PendingTaskCreate = { key: string; id: string; payload: TaskCreatePayload };

function summaryStatus(status: string): string {
  if (status === 'pending_review') return '待审';
  if (status === 'accepted') return '已接受';
  if (status === 'stale') return '来源已变化';
  if (status === 'superseded') return '旧版本';
  return status;
}

function decisionStatus(status: string): string {
  if (status === 'proposed') return '待确认';
  if (status === 'accepted') return '已接受';
  if (status === 'stale') return '来源已变化';
  if (status === 'superseded') return '旧版本';
  return status;
}

function batchStatus(status: string): string {
  const labels: Record<string, string> = {
    planned: '待开始', queued: '排队中', running: '执行中', in_progress: '进行中',
    waiting_user: '等待作者确认', pause_requested: '正在安全暂停', paused: '已暂停',
    succeeded: '已完成', partially_failed: '部分失败', failed: '失败', canceled: '已取消',
    outcome_unknown: '结果未知',
  };
  return labels[status] ?? '状态未知';
}

function batchItemStatus(status: string): string {
  const labels: Record<string, string> = {
    pending: '待执行', queued: '排队', running: '执行中', waiting_user: '等待确认',
    succeeded: '已完成', failed: '失败', canceled: '已取消', outcome_unknown: '结果未知', unknown: '状态未知',
  };
  return labels[status] ?? '状态未知';
}

function usageText(usage?: AgentUsageSummary): string {
  if (!usage || usage.state === 'unknown') return '用量未知';
  const requests = usage.requests === null ? '请求数未知' : `模型请求 ${usage.requests} 次`;
  const tokens = usage.input_tokens === null && usage.output_tokens === null && usage.total_tokens === null
    ? 'token 数未知'
    : `输入 ${usage.input_tokens ?? '未知'} · 输出 ${usage.output_tokens ?? '未知'} · 合计 ${usage.total_tokens ?? '未知'} tokens`;
  const cost = usage.cost !== null && usage.price_version
    ? `费用 ${usage.cost}（价格版本 ${usage.price_version}）`
    : '费用未知';
  return [requests, tokens, cost].join(' · ');
}

export function TaskContextPanel({
  projectId,
  sessionId,
}: {
  projectId: string;
  sessionId: string | null;
}) {
  const sessionRows = useAgentStore((state) => state.sessions);
  const setTaskBinding = useAgentStore((state) => state.setTaskBinding);
  const tree = useTreeStore((state) => (state.projectId === projectId ? state.tree : null));
  const treeStatus = useTreeStore((state) => state.status);
  const treeProjectId = useTreeStore((state) => state.projectId);
  const loadTree = useTreeStore((state) => state.load);

  const [tasks, setTasks] = useState<AgentTaskRow[]>([]);
  const [tasksLoading, setTasksLoading] = useState(true);
  const [selectedTaskId, setSelectedTaskId] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [targetSearch, setTargetSearch] = useState('');
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([]);
  const [summaryDraft, setSummaryDraft] = useState('');
  const [summaryItemId, setSummaryItemId] = useState('');
  const [editingSummary, setEditingSummary] = useState<{ id: string; version: number; text: string } | null>(null);
  const [editingDecision, setEditingDecision] = useState<{ id: string; version: number; text: string } | null>(null);
  const [summaries, setSummaries] = useState<AgentTaskSummaryRow[]>([]);
  const [decisions, setDecisions] = useState<AgentTaskDecisionRow[]>([]);
  const [batches, setBatches] = useState<AgentTaskBatchRow[]>([]);
  const [batchSelection, setBatchSelection] = useState<string[]>([]);
  const [batchesLoading, setBatchesLoading] = useState(false);
  const [batchCreateUnknown, setBatchCreateUnknown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [recordRefresh, setRecordRefresh] = useState(0);
  const pendingRequestIds = useRef(new Map<string, string>());
  const pendingTaskCreate = useRef<PendingTaskCreate | null>(null);
  const [createOutcomeUnknown, setCreateOutcomeUnknown] = useState(false);

  function requestFor(operation: string, payload: unknown): { key: string; id: string } {
    const key = `${operation}:${JSON.stringify(payload)}`;
    const id = pendingRequestIds.current.get(key) ?? requestId();
    pendingRequestIds.current.set(key, id);
    return { key, id };
  }

  function clearRequest(key: string) {
    pendingRequestIds.current.delete(key);
  }

  const documents = useMemo<DocumentEntry[]>(
    () => (tree ? flattenTree(tree.root).filter((entry): entry is DocumentEntry => entry.kind === 'document' && entry.documentId !== null) : []),
    [tree],
  );
  const selectedTask = tasks.find((task) => task.task_id === selectedTaskId) ?? null;
  const matchingDocuments = useMemo(() => {
    const needle = targetSearch.trim().toLowerCase();
    if (!needle) return documents;
    return documents.filter((document) =>
      document.name.toLowerCase().includes(needle) || document.path.toLowerCase().includes(needle),
    );
  }, [documents, targetSearch]);
  const visibleDocuments = matchingDocuments.slice(0, 32);
  const currentSessionLinked = Boolean(
    sessionId && selectedTask?.sessions.some((link) => link.session_id === sessionId),
  );

  useEffect(() => {
    let cancelled = false;
    setTasksLoading(true);
    setNotice('');
    setSelectedTaskId('');
    pendingTaskCreate.current = null;
    setCreateOutcomeUnknown(false);
    void fetchAgentTasks(projectId).then((result) => {
      if (cancelled) return;
      setTasksLoading(false);
      if (result.kind === 'ok') {
        setTasks(result.tasks);
        setSelectedTaskId(result.tasks[0]?.task_id ?? '');
      } else {
        setTasks([]);
        setNotice(errorText(result));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    if (treeProjectId !== projectId || treeStatus === 'idle') {
      void loadTree(projectId);
    }
  }, [projectId, treeProjectId, treeStatus, loadTree]);

  useEffect(() => {
    let cancelled = false;
    setSummaries([]);
    setDecisions([]);
    setEditingSummary(null);
    setEditingDecision(null);
    if (!selectedTaskId) return () => { cancelled = true; };
    void Promise.all([
      fetchAgentTaskSummaries(projectId, selectedTaskId),
      fetchAgentTaskDecisions(projectId, selectedTaskId),
    ]).then(([summaryResult, decisionResult]) => {
      if (cancelled) return;
      if (summaryResult.kind === 'ok') setSummaries(summaryResult.summaries);
      else setNotice(errorText(summaryResult));
      if (decisionResult.kind === 'ok') setDecisions(decisionResult.decisions);
      else setNotice(errorText(decisionResult));
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, selectedTaskId, recordRefresh]);

  useEffect(() => {
    let cancelled = false;
    setBatches([]);
    setBatchSelection([]);
    setBatchesLoading(Boolean(selectedTaskId));
    if (!selectedTaskId) return () => { cancelled = true; };
    void fetchAgentTaskBatches(projectId, selectedTaskId).then((result) => {
      if (cancelled) return;
      setBatchesLoading(false);
      if (result.kind === 'ok') {
        setBatches(result.batches);
        const included = new Set(result.batches.flatMap((batch) => batch.items.map((item) => item.item_id)));
        setBatchSelection((selectedTask?.items ?? []).filter((item) => !included.has(item.item_id)).map((item) => item.item_id));
      } else {
        setBatches([]);
        setNotice(errorText(result));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, selectedTaskId]);

  useEffect(() => {
    const binding = useAgentStore.getState().taskBinding;
    if (binding && selectedTaskId && binding.taskId !== selectedTaskId) setTaskBinding(null);
  }, [selectedTaskId, setTaskBinding]);

  const batchedItemIds = new Set(batches.flatMap((batch) => batch.items.map((item) => item.item_id)));
  const availableBatchItems = selectedTask?.items.filter((item) => !batchedItemIds.has(item.item_id)) ?? [];

  async function refreshBatches() {
    if (!selectedTaskId || batchesLoading) return;
    setBatchesLoading(true);
    const result = await fetchAgentTaskBatches(projectId, selectedTaskId);
    setBatchesLoading(false);
    if (result.kind === 'ok') {
      setBatches(result.batches);
      setNotice('批次进度已从服务端刷新。');
    } else setNotice(errorText(result));
  }

  async function createBatch() {
    if (!selectedTask || batchSelection.length === 0 || busy) return;
    setBusy(true);
    setNotice('');
    const itemIds = availableBatchItems.filter((item) => batchSelection.includes(item.item_id)).map((item) => item.item_id);
    const payload = { taskId: selectedTask.task_id, itemIds };
    const request = requestFor('create-batch', payload);
    const result = await createAgentTaskBatch(projectId, selectedTask.task_id, { requestId: request.id, itemIds });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setBatchCreateUnknown(false);
      setBatches((current) => [result.batch, ...current.filter((batch) => batch.batch_id !== result.batch.batch_id)]);
      setBatchSelection((current) => current.filter((itemId) => !itemIds.includes(itemId)));
      setNotice('批次已保存。逐项选择后，消息会绑定到对应目标；执行与写入仍由当前会话授权。');
    } else {
      if (result.kind !== 'unknown') clearRequest(request.key);
      setBatchCreateUnknown(result.kind === 'unknown');
      setNotice(errorText(result));
    }
    setBusy(false);
  }

  async function controlBatch(batch: AgentTaskBatchRow, action: 'pause' | 'resume') {
    if (!selectedTask || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, batchId: batch.batch_id, expectedControlVersion: batch.control_version };
    const request = requestFor(`${action}-batch`, payload);
    const result = action === 'pause'
      ? await pauseAgentTaskBatch(projectId, selectedTask.task_id, batch.batch_id, {
          requestId: request.id, expectedControlVersion: batch.control_version,
        })
      : await resumeAgentTaskBatch(projectId, selectedTask.task_id, batch.batch_id, {
          requestId: request.id, expectedControlVersion: batch.control_version,
        });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setBatches((current) => current.map((row) => row.batch_id === batch.batch_id ? result.batch : row));
      setNotice(action === 'pause' ? '已请求安全暂停；正在运行的操作到达可确认边界后停止。' : '已请求继续；服务端先重验来源与授权。');
    } else {
      if (result.kind !== 'unknown') clearRequest(request.key);
      setNotice(errorText(result));
    }
    setBusy(false);
  }

  async function createTask() {
    if (busy) return;
    setBusy(true);
    setNotice('');

    let pending = pendingTaskCreate.current;
    if (!pending) {
      const normalizedTitle = title.trim();
      const chosen = documents.filter((document) => selectedDocumentIds.includes(document.documentId ?? ''));
      if (!normalizedTitle || chosen.length === 0 || chosen.length > 32) {
        setBusy(false);
        return;
      }
      const items: TaskCreateItem[] = [];
      for (const document of chosen) {
        if (!document.documentId) continue;
        const source = await readDocument(projectId, document.documentId);
        if (source.kind !== 'ok') {
          setNotice(source.kind === 'failed' && source.detail === 'network'
            ? '读取文稿版本失败，任务尚未创建。可以重新读取并重试。'
            : errorText(source));
          setBusy(false);
          return;
        }
        items.push({
          targetKind: 'document',
          targetId: document.documentId,
          baseVersion: source.fingerprint,
          label: document.name,
        });
      }
      const payload: TaskCreatePayload = { title: normalizedTitle, items };
      const request = requestFor('create-task', payload);
      pending = { ...request, payload };
      pendingTaskCreate.current = pending;
    }

    const result = await createAgentTask(projectId, { requestId: pending.id, ...pending.payload });
    if (result.kind !== 'ok') {
      if (result.kind === 'unknown') {
        setCreateOutcomeUnknown(true);
      } else {
        clearRequest(pending.key);
        pendingTaskCreate.current = null;
        setCreateOutcomeUnknown(false);
      }
      setNotice(errorText(result));
      setBusy(false);
      return;
    }
    clearRequest(pending.key);
    pendingTaskCreate.current = null;
    setCreateOutcomeUnknown(false);

    let created = result.task;
    setTasks((current) => [created, ...current.filter((task) => task.task_id !== created.task_id)]);
    setSelectedTaskId(created.task_id);
    setCreateOpen(false);
    setTitle('');
    setSelectedDocumentIds([]);
    if (sessionId) {
      const linkPayload = { taskId: created.task_id, sessionId, relation: 'continuation' as const };
      const linkRequest = requestFor('link-session', linkPayload);
      const link = await linkAgentTaskSession(projectId, created.task_id, {
        requestId: linkRequest.id,
        sessionId,
        relation: 'continuation',
      });
      if (link.kind === 'ok') {
        clearRequest(linkRequest.key);
        created = { ...created, sessions: [...created.sessions, link.link] };
        setTasks((current) => current.map((task) => task.task_id === created.task_id ? created : task));
        setNotice('任务已创建，并已关联当前会话。会话历史与授权保持独立。');
      } else {
        setNotice(`任务已创建，但当前会话关联失败：${errorText(link)}`);
      }
    } else {
      setNotice('任务已创建。选择一个会话后，可将它关联到此任务。');
    }
    setBusy(false);
  }

  async function linkCurrentSession() {
    if (!selectedTask || !sessionId || currentSessionLinked || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, sessionId, relation: 'continuation' as const };
    const request = requestFor('link-session', payload);
    const result = await linkAgentTaskSession(projectId, selectedTask.task_id, {
      requestId: request.id,
      sessionId,
      relation: 'continuation',
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setTasks((current) => current.map((task) => task.task_id === selectedTask.task_id
        ? { ...task, sessions: [...task.sessions, result.link] }
        : task));
      setNotice('当前会话已关联。会话历史与授权保持独立。');
    } else setNotice(errorText(result));
    setBusy(false);
  }

  async function saveSummary() {
    if (!selectedTask || !summaryDraft.trim() || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, contentText: summaryDraft.trim(), itemId: summaryItemId || null };
    const request = requestFor('create-summary', payload);
    const result = await createAgentTaskSummary(projectId, selectedTask.task_id, {
      requestId: request.id,
      contentText: payload.contentText,
      itemId: payload.itemId,
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setSummaryDraft('');
      setSummaryItemId('');
      setNotice('摘要已保存为待审版本。');
      setRecordRefresh((version) => version + 1);
    } else setNotice(errorText(result));
    setBusy(false);
  }

  async function saveSummaryRevision() {
    if (!selectedTask || !editingSummary || !editingSummary.text.trim() || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, summaryId: editingSummary.id, expectedVersion: editingSummary.version, contentText: editingSummary.text.trim() };
    const request = requestFor('revise-summary', payload);
    const result = await reviseAgentTaskSummary(projectId, selectedTask.task_id, editingSummary.id, {
      requestId: request.id,
      expectedVersion: payload.expectedVersion,
      contentText: payload.contentText,
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setEditingSummary(null);
      setNotice('摘要修订已保存，仍待审阅。');
      setRecordRefresh((version) => version + 1);
    } else setNotice(errorText(result));
    setBusy(false);
  }

  async function acceptSummary(summary: AgentTaskSummaryRow) {
    if (!selectedTask || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, summaryId: summary.summary_id, expectedVersion: summary.version };
    const request = requestFor('accept-summary', payload);
    const result = await acceptAgentTaskSummary(projectId, selectedTask.task_id, summary.summary_id, {
      requestId: request.id,
      expectedVersion: payload.expectedVersion,
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setNotice('摘要已接受，并生成作者决定。');
      setRecordRefresh((version) => version + 1);
    } else setNotice(errorText(result));
    setBusy(false);
  }

  async function saveDecisionRevision() {
    if (!selectedTask || !editingDecision || !editingDecision.text.trim() || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, decisionId: editingDecision.id, expectedVersion: editingDecision.version, contentText: editingDecision.text.trim() };
    const request = requestFor('revise-decision', payload);
    const result = await reviseAgentTaskDecision(projectId, selectedTask.task_id, editingDecision.id, {
      requestId: request.id,
      expectedVersion: payload.expectedVersion,
      contentText: payload.contentText,
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setEditingDecision(null);
      setNotice('决定修订已保存为待确认版本。');
      setRecordRefresh((version) => version + 1);
    } else setNotice(errorText(result));
    setBusy(false);
  }

  async function acceptDecision(decision: AgentTaskDecisionRow) {
    if (!selectedTask || busy) return;
    setBusy(true);
    const payload = { taskId: selectedTask.task_id, decisionId: decision.decision_id, expectedVersion: decision.version };
    const request = requestFor('accept-decision', payload);
    const result = await acceptAgentTaskDecision(projectId, selectedTask.task_id, decision.decision_id, {
      requestId: request.id,
      expectedVersion: payload.expectedVersion,
    });
    if (result.kind === 'ok') {
      clearRequest(request.key);
      setNotice('作者决定已接受。');
      setRecordRefresh((version) => version + 1);
    } else setNotice(errorText(result));
    setBusy(false);
  }

  return (
    <section aria-label="多目标任务" className="space-y-3 border-b border-line pb-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-[12px] font-medium" htmlFor="agent-task-select">多目标任务</label>
        <select
          id="agent-task-select"
          aria-label="选择多目标任务"
          value={selectedTaskId}
          onChange={(event) => {
            setSelectedTaskId(event.target.value);
            setNotice('');
          }}
          disabled={tasksLoading || tasks.length === 0}
          className="h-8 min-w-40 max-w-[24ch] rounded-control bg-field px-2 text-[13px] text-ink shadow-inset-field"
        >
          {tasksLoading ? <option key="loading" value="">正在载入任务…</option> : null}
          {!tasksLoading && tasks.length === 0 ? <option key="empty" value="">还没有多目标任务</option> : null}
          {tasks.map((task) => <option key={task.task_id} value={task.task_id}>{task.title}</option>)}
        </select>
        <Button variant="secondary" size="sm" onClick={() => setCreateOpen((open) => !open)}>
          {createOpen ? '取消新建' : '新建多目标任务'}
        </Button>
        {selectedTask && sessionId ? (
          <Button
            variant="quiet"
            size="sm"
            disabled={currentSessionLinked || busy}
            onClick={() => void linkCurrentSession()}
          >
            {currentSessionLinked ? '当前会话已关联' : '关联当前会话'}
          </Button>
        ) : null}
      </div>

      {createOpen ? (
        <div className="space-y-2 rounded-card border border-line bg-inset p-3">
          <label className="block text-[12px] font-medium" htmlFor="agent-task-title">任务名称</label>
          <input
            id="agent-task-title"
            aria-label="多目标任务名称"
            maxLength={160}
            value={title}
            disabled={busy || createOutcomeUnknown}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="例如：检查三章中的失踪线索"
            className="h-9 w-full rounded-control bg-field px-2 text-[13px] text-ink shadow-inset-field placeholder:text-ink-3"
          />
          <div className="space-y-1">
            <p className="text-[12px] font-medium">绑定文稿目标</p>
            <label className="sr-only" htmlFor="agent-task-target-search">搜索文稿目标</label>
            <input
              id="agent-task-target-search"
              aria-label="搜索文稿目标"
              type="search"
              value={targetSearch}
              disabled={busy || createOutcomeUnknown}
              onChange={(event) => setTargetSearch(event.target.value)}
              placeholder="按名称或路径筛选"
              className="h-8 w-full rounded-control bg-field px-2 text-[12px] text-ink shadow-inset-field placeholder:text-ink-3"
            />
            {treeStatus === 'loading' || treeStatus === 'idle' ? (
              <p className="text-[12px] text-ink-2">正在读取文稿…</p>
            ) : treeStatus !== 'ready' ? (
              <p role="alert" className="text-[12px] text-red">文稿列表载入失败，请先重试文稿工作区。</p>
            ) : documents.length === 0 ? (
              <p className="text-[12px] text-ink-2">没有已登记的文稿可绑定。先在文稿工作区扫描文件。</p>
            ) : matchingDocuments.length === 0 ? (
              <p className="text-[12px] text-ink-2">没有匹配的文稿。</p>
            ) : (
              <ul className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
                {visibleDocuments.map((document) => (
                  <li key={document.documentId}>
                    <label className="flex min-w-0 items-start gap-2 rounded-control px-1 py-1 text-[12px] hover:bg-hover">
                      <input
                        type="checkbox"
                        checked={selectedDocumentIds.includes(document.documentId ?? '')}
                        disabled={busy || createOutcomeUnknown}
                        onChange={(event) => setSelectedDocumentIds((current) => event.target.checked
                          ? [...current, document.documentId ?? ''].filter(Boolean)
                          : current.filter((id) => id !== document.documentId))}
                      />
                      <span className="min-w-0">
                        <span className="block truncate">{document.name}</span>
                        <span className="block truncate text-ink-2">{document.path}</span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
            {matchingDocuments.length > visibleDocuments.length ? (
              <p className="text-[11px] text-ink-2">当前列出前 32 份文稿，继续输入名称或路径以筛选更多。</p>
            ) : null}
          </div>
          <p className="text-[11px] text-ink-2">创建时读取每份文稿的当前指纹。此操作只登记目标，不运行模型或写入文稿。</p>
          <Button
            variant="primary"
            size="sm"
            disabled={busy || (!createOutcomeUnknown && (!title.trim() || selectedDocumentIds.length === 0 || selectedDocumentIds.length > 32 || treeStatus !== 'ready'))}
            onClick={() => void createTask()}
            aria-busy={busy || undefined}
          >
            {createOutcomeUnknown ? '重试创建任务' : '创建任务'}
          </Button>
        </div>
      ) : null}

      {selectedTask ? (
        <div className="grid gap-4 md:grid-cols-2">
          <section aria-label="目标文稿" className="min-w-0">
            <h2 className="text-[13px] font-semibold">目标文稿 <span className="font-normal text-ink-2">{selectedTask.items.length}</span></h2>
            {selectedTask.items.length === 0 ? (
              <p className="mt-1 text-[12px] text-ink-2">这个任务还没有目标。</p>
            ) : (
              <ol className="mt-1 space-y-1">
                {selectedTask.items.map((item) => (
                  <li key={item.item_id} className="flex min-w-0 items-baseline gap-2 text-[12px]">
                    <span className="shrink-0 text-ink-2">{item.ordinal + 1}.</span>
                    <span className="min-w-0 truncate">{item.label || item.target_id}</span>
                    <span className="shrink-0 text-ink-2">{item.target_kind === 'chapter' ? '章节' : '文稿'}</span>
                    <code className="max-w-24 truncate text-[10px] text-ink-2" title={item.base_version}>{item.base_version}</code>
                  </li>
                ))}
              </ol>
            )}
            <h3 className="mt-3 text-[12px] font-semibold">关联会话</h3>
            {selectedTask.sessions.length === 0 ? (
              <p className="mt-1 text-[12px] text-ink-2">尚未关联会话。可先从左侧打开或新建会话，再关联到此任务。</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {selectedTask.sessions.map((link) => {
                  const session = sessionRows.find((row) => row.id === link.session_id);
                  return (
                    <li key={link.link_id} className="truncate text-[12px] text-ink-2">
                      {session?.title || link.session_id} · {link.relation === 'review' ? '审阅' : link.relation === 'item_work' ? '处理目标' : '继续'}
                    </li>
                  );
                })}
              </ul>
            )}
            <section aria-label="执行批次" className="mt-3 border-t border-line pt-3">
              <div className="flex items-center gap-2">
                <h3 className="text-[12px] font-semibold">执行批次</h3>
                <Button variant="quiet" size="xs" disabled={batchesLoading} onClick={() => void refreshBatches()}>
                  {batchesLoading ? '正在刷新…' : '刷新进度'}
                </Button>
              </div>
              {batchesLoading && batches.length === 0 ? <p role="status" className="mt-1 text-[11px] text-ink-2">正在恢复批次进度…</p> : null}
              {!batchesLoading && batches.length === 0 ? <p className="mt-1 text-[11px] text-ink-2">尚无执行批次。选择未分批的目标后创建；创建批次不会自动调用模型。</p> : null}
              {availableBatchItems.length > 0 ? (
                <div className="mt-2 space-y-1 rounded-control bg-inset p-2">
                  <p className="text-[11px] text-ink-2">加入新批次</p>
                  {availableBatchItems.map((item) => (
                    <label key={item.item_id} className="flex items-center gap-2 text-[11px]">
                      <input
                        type="checkbox"
                        aria-label={`加入批次：${item.label || item.target_id}`}
                        checked={batchSelection.includes(item.item_id)}
                        disabled={busy || batchesLoading || batchCreateUnknown}
                        onChange={(event) => setBatchSelection((current) => event.target.checked
                          ? [...current, item.item_id]
                          : current.filter((id) => id !== item.item_id))}
                      />
                      <span>{item.label || item.target_id}</span>
                    </label>
                  ))}
                  <Button
                    variant="secondary"
                    size="xs"
                    disabled={busy || batchesLoading || batchSelection.length === 0}
                    onClick={() => void createBatch()}
                    aria-busy={busy || undefined}
                  >
                    {batchCreateUnknown ? '重试创建批次' : '创建批次'}
                  </Button>
                </div>
              ) : null}
              {batches.length > 0 ? (
                <ul className="mt-2 space-y-2">
                  {batches.map((batch) => {
                    const firstPending = batch.items.find((item) => item.status === 'pending');
                    const eligibleStatuses = new Set(['planned', 'queued', 'running', 'in_progress']);
                    const canPause = ['queued', 'running', 'in_progress', 'waiting_user'].includes(batch.status);
                    return (
                      <li key={batch.batch_id} className="rounded-control border border-line bg-surface p-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-[11px] font-medium">{batchStatus(batch.status)} · {batch.progress.completed}/{batch.progress.total}</p>
                          {canPause ? <Button variant="quiet" size="xs" disabled={busy} onClick={() => void controlBatch(batch, 'pause')}>暂停批次</Button> : null}
                          {batch.status === 'paused' ? <Button variant="secondary" size="xs" disabled={busy} onClick={() => void controlBatch(batch, 'resume')}>继续批次</Button> : null}
                        </div>
                        <p className="mt-1 text-[10px] text-ink-2">
                          状态计数：{Object.entries(batch.progress.counts).filter(([, count]) => count > 0)
                            .map(([status, count]) => `${batchItemStatus(status)} ${count}`).join(' · ') || '0'}
                        </p>
                        <p className="mt-1 text-[10px] text-ink-3" data-testid="task-batch-usage">
                          累计用量：{usageText(batch.usage)}
                        </p>
                        {batch.status === 'pause_requested' ? <p role="status" className="mt-1 text-[10px] text-ink-2">等待当前操作到达安全边界。</p> : null}
                        <ol className="mt-1 space-y-1">
                          {batch.items.map((batchItem) => {
                            const taskItem = selectedTask.items.find((item) => item.item_id === batchItem.item_id);
                            const isNext = firstPending?.batch_item_id === batchItem.batch_item_id;
                            const earlierSucceeded = batch.items.filter((item) => item.ordinal < batchItem.ordinal).every((item) => item.status === 'succeeded');
                            const canBind = isNext && earlierSucceeded && eligibleStatuses.has(batch.status) && currentSessionLinked && Boolean(sessionId);
                            return (
                              <li key={batchItem.batch_item_id} className="flex flex-wrap items-center gap-2 text-[10px] text-ink-2">
                                <span>{batchItem.ordinal + 1}. {taskItem?.label || batchItem.item_id} · {batchItemStatus(batchItem.status)}</span>
                                {batchItem.attempts && batchItem.attempts.length > 1 ? (
                                  <span className="text-ink-3">
                                    {batchItem.attempts.map((attempt) => `第 ${attempt.attempt_no} 次 ${batchItemStatus(attempt.status)}`).join('；')}
                                  </span>
                                ) : null}
                                {canBind ? (
                                  <Button
                                    variant="quiet"
                                    size="xs"
                                    onClick={() => setTaskBinding({
                                      taskId: selectedTask.task_id,
                                      batchId: batch.batch_id,
                                      itemId: batchItem.item_id,
                                      label: taskItem?.label || batchItem.item_id,
                                    })}
                                  >
                                    选择此项到输入区
                                  </Button>
                                ) : null}
                              </li>
                            );
                          })}
                        </ol>
                        {!currentSessionLinked ? <p className="mt-1 text-[10px] text-ink-2">关联当前会话后才能从这里选择执行目标。</p> : null}
                      </li>
                    );
                  })}
                </ul>
              ) : null}
            </section>
          </section>

          <section aria-label="任务摘要与决定" className="min-w-0 space-y-3">
            <div>
              <h2 className="text-[13px] font-semibold">任务摘要</h2>
              <label className="sr-only" htmlFor="task-summary-draft">任务摘要</label>
              <textarea
                id="task-summary-draft"
                aria-label="任务摘要"
                rows={2}
                maxLength={20_000}
                value={summaryDraft}
                onChange={(event) => setSummaryDraft(event.target.value)}
                placeholder="手工记录已核实的进展或需要延续的线索"
                className="mt-1 w-full resize-y rounded-control bg-field p-2 text-[12px] text-ink shadow-inset-field placeholder:text-ink-3"
              />
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <label className="sr-only" htmlFor="task-summary-item">摘要对应的目标</label>
                <select
                  id="task-summary-item"
                  aria-label="摘要对应的目标"
                  value={summaryItemId}
                  onChange={(event) => setSummaryItemId(event.target.value)}
                  className="h-8 max-w-56 rounded-control bg-field px-2 text-[12px] text-ink shadow-inset-field"
                >
                  <option key="whole-task" value="">整个任务</option>
                  {selectedTask.items.map((item) => <option key={item.item_id} value={item.item_id}>{item.label || item.target_id}</option>)}
                </select>
                <Button variant="secondary" size="sm" disabled={busy || !summaryDraft.trim()} onClick={() => void saveSummary()}>
                  保存待审摘要
                </Button>
              </div>
              {summaries.length === 0 ? <p className="mt-2 text-[12px] text-ink-2">还没有摘要。手工保存的摘要会保持待审，接受后才成为作者决定。</p> : (
                <ul className="mt-2 space-y-2">
                  {summaries.map((summary) => (
                    <li key={summary.summary_id} className="border-t border-line pt-2">
                      <div className="flex items-center gap-2 text-[11px] text-ink-2">
                        <span>{summaryStatus(summary.status)}</span>
                        <span>修订 {summary.revision}</span>
                        {summary.source_turn_id ? <span>回合 {summary.source_turn_id} · v{summary.source_version}</span> : null}
                        {summary.source_artifact_id ? <span>成果 {summary.source_artifact_id} · v{summary.source_version}</span> : null}
                        {summary.item_id ? <span>{selectedTask.items.find((item) => item.item_id === summary.item_id)?.label ?? '目标摘要'}</span> : null}
                      </div>
                      {editingSummary?.id === summary.summary_id ? (
                        <div className="mt-1 space-y-1">
                          <textarea
                            aria-label="编辑摘要"
                            rows={3}
                            value={editingSummary.text}
                            onChange={(event) => setEditingSummary({ ...editingSummary, text: event.target.value })}
                            className="w-full resize-y rounded-control bg-field p-2 text-[12px] text-ink shadow-inset-field"
                          />
                          <div className="flex gap-2">
                            <Button variant="secondary" size="xs" disabled={busy || !editingSummary.text.trim()} onClick={() => void saveSummaryRevision()}>保存修订</Button>
                            <Button variant="quiet" size="xs" onClick={() => setEditingSummary(null)}>取消</Button>
                          </div>
                        </div>
                      ) : <p className="mt-1 whitespace-pre-wrap text-[12px]">{summary.content_text}</p>}
                      {summary.stale_reason ? <p className="mt-1 text-[11px] text-orange">来源已变化：{summary.stale_reason}</p> : null}
                      {summary.status === 'pending_review' && editingSummary?.id !== summary.summary_id ? (
                        <div className="mt-1 flex gap-2">
                          <Button variant="quiet" size="xs" disabled={busy} onClick={() => setEditingSummary({ id: summary.summary_id, version: summary.version, text: summary.content_text })}>编辑摘要</Button>
                          <Button variant="secondary" size="xs" disabled={busy} onClick={() => void acceptSummary(summary)}>接受为决定</Button>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div>
              <h2 className="text-[13px] font-semibold">作者决定</h2>
              {decisions.length === 0 ? <p className="mt-1 text-[12px] text-ink-2">接受摘要后，决定会显示在这里。</p> : (
                <ul className="mt-1 space-y-2">
                  {decisions.map((decision) => (
                    <li key={decision.decision_id} className="border-t border-line pt-2">
                      <div className="flex items-center gap-2 text-[11px] text-ink-2">
                        <span>{decisionStatus(decision.status)}</span>
                        <span>修订 {decision.revision}</span>
                        {decision.source_summary_id ? <span>摘要 {decision.source_summary_id}</span> : null}
                      </div>
                      {editingDecision?.id === decision.decision_id ? (
                        <div className="mt-1 space-y-1">
                          <textarea
                            aria-label="编辑决定"
                            rows={3}
                            value={editingDecision.text}
                            onChange={(event) => setEditingDecision({ ...editingDecision, text: event.target.value })}
                            className="w-full resize-y rounded-control bg-field p-2 text-[12px] text-ink shadow-inset-field"
                          />
                          <div className="flex gap-2">
                            <Button variant="secondary" size="xs" disabled={busy || !editingDecision.text.trim()} onClick={() => void saveDecisionRevision()}>保存决定修订</Button>
                            <Button variant="quiet" size="xs" onClick={() => setEditingDecision(null)}>取消</Button>
                          </div>
                        </div>
                      ) : <p className="mt-1 whitespace-pre-wrap text-[12px]">{decision.content_text}</p>}
                      {decision.stale_reason ? <p className="mt-1 text-[11px] text-orange">来源已变化：{decision.stale_reason}</p> : null}
                      {decision.status === 'proposed' && editingDecision?.id !== decision.decision_id ? (
                        <div className="mt-1 flex gap-2">
                          <Button variant="quiet" size="xs" disabled={busy} onClick={() => setEditingDecision({ id: decision.decision_id, version: decision.version, text: decision.content_text })}>编辑决定</Button>
                          <Button variant="secondary" size="xs" disabled={busy} onClick={() => void acceptDecision(decision)}>接受决定</Button>
                        </div>
                      ) : null}
                      {decision.status === 'accepted' && editingDecision?.id !== decision.decision_id ? (
                        <Button variant="quiet" size="xs" disabled={busy} onClick={() => setEditingDecision({ id: decision.decision_id, version: decision.version, text: decision.content_text })}>修订决定</Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>
      ) : !tasksLoading && tasks.length === 0 ? (
        <p className="text-[12px] text-ink-2">多目标任务用于把数份文稿与多个会话关联起来，创建时不会启动模型。</p>
      ) : null}

      {notice ? <p role="status" aria-live="polite" className="text-[12px] text-ink-2">{notice}</p> : null}
    </section>
  );
}
