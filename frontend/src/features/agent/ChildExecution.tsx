import { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import type { AgentChildRunView } from '../../domain/agentStream';
import { fetchChildTranscript, type ChildTranscriptResponse, type ChildTranscriptStep } from '../../services/agent';
import { childRunIsActive, childTraceView, isPlotReview } from './ChildRuns';
import { ExecutionProcessList, type ProcessItem } from './timeline/ExecutionProcessGroup';
import type { ExecutionCall } from './timeline/eventProjection';

function processItems(child: AgentChildRunView, steps: ChildTranscriptStep[]) {
  const items: ProcessItem[] = [];
  const pending: ExecutionCall[] = [];
  const active = childRunIsActive(child.status);
  for (const raw of steps) {
    const step = childTraceView(child, raw);
    const key = String(step.index);
    if (step.kind === 'task') continue;
    if (step.kind === 'thinking') {
      if (step.redacted || step.summary.trim()) items.push({
        kind: 'thinking', key, label: '思考',
        text: step.redacted ? '这段思考已由服务商隐藏。' : step.summary,
      });
      continue;
    }
    if (step.kind === 'tool_call' || step.kind === 'tool_result') {
      const result = step.kind === 'tool_result';
      const match = result ? pending.findIndex(call => step.call_id
        ? call.key === step.call_id : call.toolName === step.tool_name) : -1;
      const call: ExecutionCall = match < 0 ? {
        key: step.call_id || 'tool-' + key, toolName: step.tool_name || '工具操作',
        status: active ? '执行中' : '状态未知', sequence: step.index, args: {}, result: null, steps: [],
      } : pending.splice(match, 1)[0];
      if (match < 0) items.push({ kind: 'tools', key, calls: [call] });
      if (result) {
        call.status = step.is_error ? '失败' : '已完成';
        call.preview = { ...call.preview, output: step.summary, artifact: step.artifact_ref };
      } else {
        call.preview = { input: step.summary };
        pending.push(call);
      }
      continue;
    }
    // The final assistant message is already rendered in full as the answer.
    if (step.kind === 'assistant') {
      const findings = child.result?.findings?.trim();
      const text = step.summary.trim();
      if (!text || isPlotReview(child) || findings?.startsWith(text) || (findings && text.startsWith(findings))) continue;
    }
    if (step.summary) items.push({
      kind: 'note', key, text: step.summary,
      label: step.kind === 'steering' ? '主助手的补充说明' : '阶段结论',
    });
  }
  return items;
}

export function ChildExecution({ child, transcript }: {
  child: AgentChildRunView; transcript: ChildTranscriptResponse | null;
}) {
  const items = useMemo(() => processItems(child, transcript?.steps ?? []), [child, transcript]);
  if (!transcript) return null;
  const calls = items.filter(item => item.kind === 'tools').length;
  const label = calls ? `执行过程 · ${calls} 次工具操作`
    : items.every(item => item.kind === 'thinking') ? '思考过程' : '执行过程';
  return (
    <>
      {items.length > 0 && (
        <div data-transcript-kind="process" className="min-w-0">
          <ExecutionProcessList items={items} label={label} running={childRunIsActive(child.status)} />
        </div>
      )}
      {!transcript.complete && !childRunIsActive(child.status) && (
        <p className="px-1 text-meta text-ink-3">仅显示部分执行记录</p>
      )}
    </>
  );
}

/** Load earlier replies only when scrolled into view. They never poll. */
export function PriorChildExecution({ projectId, sessionId, turnId, child }: {
  projectId: string; sessionId: string; turnId: string; child: AgentChildRunView;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [transcript, setTranscript] = useState<ChildTranscriptResponse | null>(null);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const id = child.child_run_id;
  useEffect(() => {
    let disposed = false;
    const load = async () => {
      const res = await fetchChildTranscript(projectId, sessionId, turnId, id);
      if (disposed) return;
      if ('kind' in res || res.child_run_id !== id) setError(true);
      else setTranscript(res);
    };
    if (typeof IntersectionObserver === 'undefined') {
      void load();
      return () => { disposed = true; };
    }
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      void load();
    });
    if (host.current) observer.observe(host.current);
    return () => { disposed = true; observer.disconnect(); };
  }, [projectId, sessionId, turnId, id, retry]);

  if (transcript) return <ChildExecution child={child} transcript={transcript} />;
  if (error) return (
    <Button size="xs" variant="quiet" className="self-start" onClick={() => { setError(false); setRetry(retry + 1); }}>
      重新加载执行记录
    </Button>
  );
  return <div ref={host} aria-hidden className="absolute size-px" />;
}
