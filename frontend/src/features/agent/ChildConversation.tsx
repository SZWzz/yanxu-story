import { useId, useLayoutEffect, useRef, useState } from 'react';
import { AgentActivity } from './timeline/ExecutionActivity';
import { UserPrompt } from './timeline/UserPrompt';
import { ChildExecution, PriorChildExecution } from './ChildExecution';
import { ChildPrompt } from './ChildPrompt';
import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import type { AgentChildRunView } from '../../domain/agentStream';
import { readChildResult, sendChildMessage, type ChildTranscriptResponse } from '../../services/agent';
import { newRequestId } from '../../state/agent';
import { childTargetKey, useChildInspectorStore, type SelectedChildRunTarget } from '../../state/childInspector';
import {
  childCompletionLabel, childFindingsText, childRunErrorLabel, childRunIsActive, childRunStatusLabel,
  childStopReasonLabel, childTaskText, formatChildProgressActivity, isPlotReview,
} from './ChildRuns';
import { AnswerBody } from './timeline/AnswerCard';

export interface ChildExchange {
  child: AgentChildRunView;
  turnId: string;
}

function Sources({ child, digest }: { child: AgentChildRunView; digest?: string }) {
  const versions = Object.entries(child.result_version ?? {}).map(([ref, version]) => ref + '@' + version);
  const checked = child.checked?.map(row => {
    if (row.ref?.startsWith('creative:')) return row.name || '本轮作者提供的材料';
    return row.ref || row.name || row.tool || row.artifact_ref || row.kind;
  }).filter(Boolean);
  const sources = child.result?.sources;
  if (!versions.length && !checked?.length && !sources?.length && !child.unverified?.length && !digest) return null;
  return (
    <details className="px-1 text-meta leading-relaxed text-ink-2">
      <summary className="w-fit cursor-pointer rounded-control py-1 hover:text-ink">来源与核查</summary>
      <div className="space-y-1 py-1">
        {sources?.length ? <p>引用来源　{sources.join('、')}</p> : null}
        {versions.length ? <p>资料版本　{versions.join('、')}</p> : null}
        {checked?.length ? <p>已核对的依据　{checked.join('、')}</p> : null}
        {child.unverified?.length ? (
          <p data-testid="child-run-unverified" className="text-orange">未核对　{child.unverified.join('、')}</p>
        ) : null}
        {digest && <p data-testid="child-inspector-full-hash" className="break-all font-mono text-ink-3">sha256:{digest}</p>}
      </div>
    </details>
  );
}

function ChildReply({ projectId, sessionId, exchange, transcript }: {
  projectId: string; sessionId: string; exchange: ChildExchange; transcript?: ChildTranscriptResponse | null;
}) {
  const { child, turnId } = exchange;
  const fullTextId = useId();
  const [expanded, setExpanded] = useState<{ text: string; next: number | null } | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState('');
  const active = childRunIsActive(child.status);
  const stop = child.status !== 'succeeded' && childStopReasonLabel(child.stop_reason);
  const text = expanded?.text ?? child.result?.findings;
  const showCompletion = !active && (child.completion !== 'complete' || stop || !text);
  async function readMore() {
    if (expanded && expanded.next === null) {
      setExpanded(null);
      return;
    }
    setReading(true);
    setError('');
    const args = [projectId, sessionId, turnId, child.child_run_id] as const;
    const result = expanded ? await readChildResult(...args, expanded.next!) : await readChildResult(...args);
    setReading(false);
    if ('kind' in result) {
      setError('读取回答失败，请重试。');
      return;
    }
    setExpanded({ text: (expanded?.text ?? '') + result.text, next: result.next_offset });
  }

  return (
    <li className="flex min-w-0 flex-col gap-2 [overflow-wrap:anywhere]" data-child-run={child.child_run_id}>
      <UserPrompt text={childTaskText(child)} />
      {active && (
        <AgentActivity startedAt={null} label={formatChildProgressActivity(child.progress)
          || (child.status === 'planned' ? '排队中' : '正在回答…')} />
      )}
      <div data-testid="turn-transcript" className="relative flex w-full flex-col gap-3">
        {transcript === undefined
          ? <PriorChildExecution projectId={projectId} sessionId={sessionId} turnId={turnId} child={child} />
          : <ChildExecution child={child} transcript={transcript} />}
        {text || child.result?.truncated ? (
          <div id={fullTextId} data-transcript-kind="answer" className="min-w-0 max-w-[var(--answer-max)]"
            data-testid={expanded ? 'child-inspector-full-text' : undefined}>
            {!text ? null : isPlotReview(child) ? (
              <p className="whitespace-pre-wrap px-1 py-1 text-body leading-relaxed text-ink">
                {childFindingsText(child, text, expanded ? expanded.next !== null : child.result?.truncated)}
              </p>
            ) : <AnswerBody projectId={projectId} text={text} />}
          </div>
        ) : null}
      </div>
      <div className="min-w-0 empty:hidden">
        {child.result?.truncated ? (
          <div className="flex flex-wrap items-center gap-1 text-meta text-ink-2">
            <Button size="xs" variant="quiet" className="text-accent-ink" disabled={reading}
              aria-controls={fullTextId} aria-expanded={expanded !== null} onClick={() => void readMore()}>
              {reading ? '读取中…' : expanded ? expanded.next !== null ? '继续读取' : '收起全文' : '读取全文'}
            </Button>
            {!isPlotReview(child) && child.result.result_chars ? <span>共 {child.result.result_chars} 字</span> : null}
          </div>
        ) : null}
        {error ? <InlineNotice tone="error" role="alert" compact>{error}</InlineNotice> : null}
        {showCompletion ? (
          <p data-testid="child-run-completion" className="mt-1 px-1 text-meta text-ink-2">
            {childCompletionLabel(child.completion)}
            {stop ? ` · ${stop}` : !text && child.status === 'succeeded' ? ' · 暂无结论内容' : ''}
          </p>
        ) : null}
        {child.error_code ? (
          <p className="mt-1 px-1 text-meta text-ink-2">{childRunErrorLabel(child.error_code)}</p>
        ) : null}
        {child.clarification?.question ? (
          <div className="mt-2 space-y-1 px-1 text-ui leading-relaxed text-ink">
            <p>{child.clarification.question}</p>
            {child.clarification.options?.map((option, index) => <p key={index}>{option}</p>)}
          </div>
        ) : null}
      </div>
      <Sources child={child} digest={expanded?.next === null ? child.result?.result_sha256 : undefined} />
    </li>
  );
}

export function ChildConversation({ target, history, siblings, transcript }: {
  transcript: ChildTranscriptResponse | null;
  target: SelectedChildRunTarget;
  history: ChildExchange[];
  siblings: AgentChildRunView[];
}) {
  const { projectId, sessionId, turnId, childRunId } = target;
  const child = history[history.length - 1].child;
  const key = childTargetKey(target);
  const draft = useChildInspectorStore(state => state.drafts[key]);
  const setDraft = useChildInspectorStore(state => state.setDraft);
  const log = useRef<HTMLOListElement>(null);
  const atBottom = useRef(true);
  const active = childRunIsActive(child.status);
  const canSend = child.status === 'succeeded' || child.status === 'failed';
  const plotReview = isPlotReview(child);
  const explainsReview = plotReview || child.material_refs.some(ref => ref.startsWith('review-findings:'));
  const unavailable = plotReview && !active && (child.status !== 'succeeded' || child.completion !== 'complete' || !child.result?.findings?.trim())
    ? '这次审查没有完整结论，请回到剧情图查看。'
    : !active && !canSend ? `任务${childRunStatusLabel(child)}，无法继续追问。` : '';
  const message = draft?.text.trim() ?? '';

  useLayoutEffect(() => {
    if (log.current && atBottom.current) log.current.scrollTop = log.current.scrollHeight;
  }, [childRunId, child.status, child.result?.findings, history.length]);

  async function submit() {
    if (!canSend || !message || !draft || unavailable || useChildInspectorStore.getState().drafts[key]?.sending) return;
    const requestId = draft.requestId ?? newRequestId();
    setDraft(key, { text: draft.text, requestId, sending: true });
    const result = await sendChildMessage(projectId, sessionId, turnId, childRunId, message, requestId);
    const current = useChildInspectorStore.getState();
    if (current.drafts[key]?.requestId !== requestId) return;
    if ('kind' in result) {
      setDraft(key, { text: draft.text, requestId, error: result.detail });
      return;
    }
    setDraft(key, null);
    // An accepted reply belongs to its original thread, even when the author navigates away.
    if (current.selected !== target) return;
    useChildInspectorStore.setState({
      selected: { ...target, childRunId: result.child.child_run_id }, snapshot: [...siblings, result.child],
    });
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ol
        ref={log}
        aria-label="协作助手对话记录"
        aria-live="polite"
        onScroll={event => {
          const el = event.currentTarget;
          atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
        }}
        className="mx-auto min-h-0 w-full max-w-[var(--reading-max)] flex-1 space-y-6 overflow-y-auto overscroll-contain px-4 py-4"
      >
        {history.map(exchange => (
          <ChildReply key={exchange.child.child_run_id} projectId={projectId} sessionId={sessionId}
            exchange={exchange} transcript={exchange.child.child_run_id === childRunId ? transcript : undefined} />
        ))}
      </ol>
      {unavailable ? <p className="border-t border-line-soft p-4 text-meta text-ink-2">{unavailable}</p> : (
        <ChildPrompt
          value={draft?.text ?? ''}
          onChange={text => setDraft(key, { text })}
          onSubmit={() => void submit()}
          submitting={Boolean(draft?.sending)}
          canSend={canSend && Boolean(message)}
          error={draft?.error}
          placeholder={child.clarification?.question ? '补充说明…' : '继续追问…'}
          hint={active ? '当前任务结束后可发送' : draft?.sending ? '正在发送…' : explainsReview ? '仅解释原审查结论' : '只读追问'}
        />
      )}
    </div>
  );
}
