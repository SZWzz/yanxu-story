import { useEffect, useRef, useState } from 'react';
import { newOperationId } from '../../lib/operationId';
import { usePlotNavigation } from '../plotNavigation';
import type { PlotBuffer } from './buffer';
import { PlotError } from './services';
import { routeScenes } from './editor';
import { reviewNotes } from './reviewText';
import { auditAfterDraft, auditing, hasUnknownOutcome, type PlotAudit, type PlotGraph } from './types';

type SubmissionError = { scope: string; message: string; uncertain?: { previousId?: string; cancel: boolean } };

/** 调度只在服务端发生。画布跟踪当前版本，不根据授权模式自行重发任务。 */
export function usePlotAudit(buffer: PlotBuffer, graph: PlotGraph, sessionId: string | null, disabled: boolean) {
  const { id, revision, audit_id, audit_status } = graph;
  const readOnly = graph.status === 'draft_ready' || graph.status === 'applied';
  const enabled = !!sessionId && !hasUnknownOutcome(graph) && !!graph.nodes.length && (readOnly
    ? auditAfterDraft(graph) && graph.session_id === sessionId
    : (!graph.session_id || graph.session_id === sessionId) && (graph.status === 'editing' || graph.status === 'review'));
  // Several attempts can review the same graph revision. Retire old advice immediately on a new summary.
  const scope = JSON.stringify([graph.project_id, graph.chapter_id, id, revision, sessionId, audit_id, audit_status]);
  const [loaded, setLoaded] = useState<{ scope: string; report: PlotAudit }>();
  const latest = loaded?.scope === scope ? loaded.report : undefined;
  const [readError, setReadError] = useState('');
  const [submissionError, setSubmissionError] = useState<SubmissionError>();
  const error = submissionError?.scope === scope ? submissionError.message : readError;
  const [submitting, setSubmitting] = useState(false);
  const [sequence, setSequence] = useState(0);
  const generation = useRef(0);
  const inFlight = useRef(false);
  const refresh = () => { setSubmissionError(undefined); setSequence(n => n + 1); };

  useEffect(() => {
    if (!enabled || submitting) return;
    const abort = new AbortController();
    const key = ++generation.current;
    let wasActive = auditing(audit_status);
    let lastId = audit_id;
    let timer: ReturnType<typeof setTimeout>;
    let checks = 0;
    const check = async () => {
      try {
        const result = await buffer.api.audit(id, abort.signal);
        if (abort.signal.aborted || key !== generation.current) return;
        if (result.revision > revision) {
          // 自动修正产生新版本。缓冲区有输入或正在写入时不会替换本地编辑。
          const next = await buffer.api.read(id, abort.signal);
          if (abort.signal.aborted || key !== generation.current) return;
          buffer.refresh(next);
          usePlotNavigation.getState().reload();
        } else if (wasActive !== auditing(result.status) || (result.id && result.id !== lastId)) {
          usePlotNavigation.getState().reload();
        }
        lastId = result.id;
        wasActive = auditing(result.status);
        setLoaded({ scope, report: result });
        setReadError('');
        // A lost POST response is reconciled only by a new audit or by the canceled audit itself.
        setSubmissionError(problem => {
          if (problem?.scope !== scope || !problem.uncertain || result.revision !== revision) return problem;
          const { previousId, cancel } = problem.uncertain;
          return result.id && (result.id !== previousId || (cancel && result.status === 'canceled')) ? undefined : problem;
        });
        if (auditing(result.status) || (result.status === 'idle' && ++checks <= 2)) {
          timer = setTimeout(check, auditing(result.status) ? 1500 : 3000);
        }
      } catch {
        if (abort.signal.aborted || key !== generation.current) return;
        setReadError('无法读取审查进度，请重新核对。');
        timer = setTimeout(check, 6000);
      }
    };
    const resume = () => setSequence(n => n + 1);
    window.addEventListener('online', resume);
    void check();
    return () => { abort.abort(); clearTimeout(timer); window.removeEventListener('online', resume); };
  }, [buffer, enabled, id, revision, scope, audit_id, audit_status, sequence, submitting]);

  const current = latest?.revision === revision ? latest : undefined;
  const newer = !!latest && latest.revision > revision;
  const status = current?.status ?? (newer || (latest && !auditing(audit_status)) ? 'stale' : audit_status ?? 'idle');
  const active = enabled && auditing(status);
  const blocked = active || submitting || (enabled && newer);
  const partial = (status === 'invalid_output' || status === 'timed_out') && !!current
    && current.completed > 0 && current.completed < current.total;
  const issues = enabled && !buffer.snapshot().dirty && (status === 'completed' || partial) && !error
    ? reviewNotes(current?.issues ?? [], routeScenes(graph)) : [];
  const counts = new Map<string, number>();
  for (const issue of issues) counts.set(issue.node_id, 1 + (counts.get(issue.node_id) ?? 0));

  const retry = status === 'timed_out' || (graph.status === 'applied'
    && ['failed', 'unavailable', 'canceled', 'invalid_output'].includes(status));
  const canSubmit = enabled && status !== 'outcome_unknown' && (!readOnly || active || retry
    || (graph.status === 'draft_ready' && status !== 'idle' && status !== 'completed'));
  const cancelId = active ? current?.id || audit_id : undefined;
  const retryId = retry ? current?.id : undefined;
  const locked = !canSubmit || disabled || !!graph.proposals.length || submitting || newer || !!error
    || (active && !cancelId) || (retry && !retryId);
  const submit = async () => {
    if (!sessionId || locked || inFlight.current) return;
    generation.current++;
    inFlight.current = true;
    setSubmitting(true);
    try {
      const report = await buffer.api.submitAudit(graph, sessionId, newOperationId(),
        cancelId ? { cancelId } : retryId ? { retryId } : undefined);
      if (buffer.snapshot().graph.revision === revision) setLoaded({ scope, report });
      setSubmissionError(undefined);
      usePlotNavigation.getState().reload();
    } catch (cause) {
      setSubmissionError(cause instanceof PlotError && cause.kind !== 'unknown'
        ? { scope, message: cause.message }
        : { scope, message: '请求结果待核对，请查看审查进度。',
          uncertain: { previousId: current?.id ?? audit_id, cancel: !!cancelId } });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  };
  return {
    enabled, active, partial, status, report: current, counts, issues, blocked, error, refresh, submitting,
    readOnly, retry, canSubmit, disabled: locked, submit,
  };
}
