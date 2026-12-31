import { useState } from 'react';

import { Button } from '../../../components/ui/Button';
import { InlineNotice } from '../../../components/ui/InlineNotice';
import { authorErrorDetail } from '../../../lib/authorLabels';
import { cn } from '../../../lib/utils';
import { fetchTurnOperations, reconcileOperation } from '../../../services/agent';
import type { AgentOperationRow, ReconcileDecision } from '../../../services/agent';
import type { TurnView } from '../../../domain/agentStream';
import { toolDisplayLabel } from './toolLabels';

/**
 * 未知结果的恢复面（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：诊断串、复制按钮、外部核对、逐条恢复。
 * 这块是"写入可能成功也可能没成功"的诚实交代，与回合渲染无关。
 */

export function turnDiagnostics(projectId: string, sessionId: string | null, turn: TurnView): string {
  return [
    `project=${projectId}`,
    `session=${sessionId ?? ''}`,
    `turn=${turn.turnId}`,
    `outcome=${turn.outcome}`,
    `code=${turn.errorCode ?? ''}`,
    `message=${turn.errorMessage ?? ''}`,
    `attempts=${turn.attemptCount}`,
  ].join('\n');
}

/**
 * 复制失败不许说"已复制"：这一串是作者拿去查问题的，静默失败等于给了一个假凭据。
 */
export function CopyDiagnosticsButton({ projectId, sessionId, turn }: { projectId: string; sessionId: string | null; turn: TurnView }) {
  const [outcome, setOutcome] = useState<'idle' | 'copied' | 'refused'>('idle');
  return (
    <Button
      size="xs"
      variant="quiet"
      onClick={() => {
        const text = turnDiagnostics(projectId, sessionId, turn);
        const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
        if (!clipboard?.writeText) {
          setOutcome('refused');
          return;
        }
        clipboard.writeText(text).then(
          () => setOutcome('copied'),
          () => setOutcome('refused'),
        );
      }}
    >
      {outcome === 'copied' ? '已复制' : outcome === 'refused' ? '复制失败，请手动记录' : '复制诊断信息'}
    </Button>
  );
}

/** `store.reconcile_operation` 唯一接受的三种工具；只读那一笔不需要判定，也不该给判定。 */
export const RECONCILABLE_TOOLS = new Set(['write_file', 'apply_patch', 'write_chapter']);

/** 外部（MCP）操作的核对由**服务端证据**决定：按钮触发核对，不接受作者的判定。 */
export function externalVerification(row: AgentOperationRow): { available: boolean; tool: string } {
  const binding = row.preview?.mcp_binding;
  if (!binding || binding.kind !== 'mcp') return { available: false, tool: '' };
  const tool = String(binding.verification?.remote_name ?? '');
  return { available: Boolean(tool), tool };
}

const OPERATION_STATUS: Record<string, string> = {
  planned: '计划中',
  running: '执行中',
  applied: '已生效',
  failed: '失败',
  outcome_unknown: '结果未知',
  reconciled: '已核对',
  stale: '已被取代',
};

/**
 * The way out of `unknown` is the server's ledger for that turn, not a resend.
 *
 * The read is on-click rather than on-mount: a column of unknown turns must not each
 * fire a request, and a verdict control that appeared by itself would read as if the
 * system had already concluded something. The verdict itself writes, so it is offered
 * only for the three tools the route accepts, on rows still sitting in
 * `outcome_unknown`, and the evidence (target hash, chapter revision) is recomputed
 * server-side — a verdict that does not hold comes back as a refusal and the ledger
 * stays as it was.
 */
function operationStatusTone(status: string): string {
  if (status === 'applied') return 'bg-green-tint text-green';
  if (status === 'failed') return 'bg-red-tint text-red';
  if (status === 'outcome_unknown') return 'bg-orange-tint text-orange';
  if (status === 'reconciled') return 'bg-accent-tint text-accent-ink';
  return 'bg-inset text-ink-3';
}

export function UnknownRecovery({
  projectId,
  sessionId,
  turn,
  embedded = false,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  embedded?: boolean;
}) {
  const [phase, setPhase] = useState<'idle' | 'loading' | 'ready' | 'failed'>('idle');
  const [operations, setOperations] = useState<AgentOperationRow[]>([]);
  const [readDetail, setReadDetail] = useState('');
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [verdict, setVerdict] = useState<string | null>(null);

  async function open() {
    setPhase('loading');
    const result = await fetchTurnOperations(projectId, sessionId, turn.turnId);
    if (result.kind === 'ok') {
      setOperations(result.operations);
      setPhase('ready');
      return;
    }
    setReadDetail(result.kind === 'not-found' ? '找不到这轮对话' : result.kind === 'unauthorized' ? '未授权' : authorErrorDetail(result.detail));
    setPhase('failed');
  }

  async function verifyExternally(row: AgentOperationRow) {
    setPendingId(row.operation_id);
    // `decision: null` = 请服务端用批准的只读工具去核对；证据不足会作为 refusal 回来。
    const result = await reconcileOperation(projectId, {
      sessionId,
      turnId: turn.turnId,
      operationId: row.operation_id,
      decision: null,
    });
    setPendingId(null);
    if (result.kind === 'ok') {
      setOperations((prev) =>
        prev.map((item) => (item.operation_id === row.operation_id ? result.operation : item)),
      );
      const applied = result.operation.status === 'reconciled'
        && (result.operation.result as { reconciled_as?: string } | undefined)?.reconciled_as === 'applied';
      setVerdict(
        `已核对外部操作：${applied ? '已生效' : '未生效'}。核对时只读取了结果，未重复操作。`,
      );
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`未核对：${authorErrorDetail(result.detail)}。结果仍然未知。`);
      return;
    }
    setVerdict(
      `未核对：${
        result.kind === 'not-found' ? '找不到这条记录' : result.kind === 'unauthorized' ? '未授权' : authorErrorDetail(result.detail)
      }。结果仍然未知。`,
    );
  }

  async function decide(row: AgentOperationRow, decision: ReconcileDecision) {
    setPendingId(row.operation_id);
    const result = await reconcileOperation(projectId, {
      sessionId,
      turnId: turn.turnId,
      operationId: row.operation_id,
      decision,
    });
    setPendingId(null);
    if (result.kind === 'ok') {
      setOperations((prev) =>
        prev.map((item) => (item.operation_id === row.operation_id ? result.operation : item)),
      );
      setVerdict(`已核对修改：${decision === 'applied' ? '已生效' : '未生效'}。`);
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`核对未通过：当前内容与所选结果不符（${authorErrorDetail(result.detail)}）。结果仍然未知。`);
      return;
    }
    setVerdict(
      `核对未通过：${
        result.kind === 'not-found' ? '找不到这条记录' : result.kind === 'unauthorized' ? '未授权' : authorErrorDetail(result.detail)
      }。还不确定核对结果是否已保存，请重新查看操作记录。`,
    );
  }

  return (
    <div
      className={cn(
        'flex flex-col gap-3 text-ui text-ink',
        !embedded && 'max-w-[var(--answer-max)] rounded-card border border-orange/25 bg-orange-tint/35 px-4 py-3',
      )}
    >
      <p role="status" className="leading-relaxed text-ink-2">
        暂时无法确认修改是否生效。为避免重复修改，请先查看操作记录，再核对实际内容。
      </p>

      <div className="flex flex-wrap items-center gap-2">
        {phase === 'idle' || phase === 'loading' ? (
          <Button size="xs" variant="secondary" disabled={phase === 'loading'} onClick={() => void open()}>
            {phase === 'loading' ? '读取操作记录…' : '查看操作记录'}
          </Button>
        ) : null}
        <CopyDiagnosticsButton projectId={projectId} sessionId={sessionId} turn={turn} />
      </div>

      {phase === 'failed' ? (
        <InlineNotice
          tone="error"
          compact
          data-testid="operation-read-failed"
          actions={
            <Button size="xs" variant="secondary" onClick={() => void open()}>
              再读一次
            </Button>
          }
        >
          读取操作记录失败：{readDetail}
        </InlineNotice>
      ) : null}

      {phase === 'ready' ? (
        <ul className="flex flex-col gap-2" data-testid="operation-list">
          {operations.length === 0 ? (
            <li className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta text-ink-2">
              这轮对话没有可供核对的修改记录。
            </li>
          ) : null}
          {operations.map((row) => (
            <li
              key={row.operation_id}
              className="flex flex-col gap-2 rounded-control border border-line-soft bg-surface p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-ink" title={row.tool_name}>
                  {toolDisplayLabel(row.tool_name)}
                </span>
                <span
                  className={cn(
                    'rounded-chip px-1.5 py-0.5 text-meta font-medium',
                    operationStatusTone(row.status),
                  )}
                >
                  {OPERATION_STATUS[row.status] ?? row.status}
                </span>
              </div>
              {row.preview?.target ? (
                <span className="break-all font-mono text-meta text-ink-2">{row.preview.target}</span>
              ) : null}
              {row.preview?.summary ? (
                <span className="text-meta text-ink-2">{row.preview.summary}</span>
              ) : null}
              {row.preview?.mcp_binding?.kind === 'mcp' && row.status === 'outcome_unknown' ? (
                externalVerification(row).available ? (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button
                      size="xs"
                      variant="secondary"
                      disabled={pendingId !== null}
                      onClick={() => void verifyExternally(row)}
                    >
                      核对外部操作结果
                    </Button>
                  </div>
                ) : (
                  <p className="text-meta text-ink-3">
                    当前项目无法自动核对这项外部操作，结果仍然未知。
                  </p>
                )
              ) : null}
              {RECONCILABLE_TOOLS.has(row.tool_name) && row.status === 'outcome_unknown' ? (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Button
                    size="xs"
                    variant="secondary"
                    disabled={pendingId !== null}
                    onClick={() => void decide(row, 'applied')}
                  >
                    已生效
                  </Button>
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={pendingId !== null}
                    onClick={() => void decide(row, 'not_applied')}
                  >
                    未生效
                  </Button>
                </div>
              ) : row.preview?.mcp_binding?.kind !== 'mcp' && row.status === 'outcome_unknown' ? (
                <p className="text-meta text-ink-3">
                  暂不支持自动核对，请先前往对应正文或资料页面确认当前状态后再决定是否重新操作。
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {verdict ? (
        <p
          data-testid="reconcile-result"
          className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta leading-relaxed text-ink-2"
        >
          {verdict}
        </p>
      ) : null}
    </div>
  );
}

/** 回复正文的排版面：15px、1.75 行距（`text-body`）、行长由 `--answer-max` 收（实测在浏览器门里量）。 */
/** `?? []` 每次渲染都是新数组，会让 `memo` 永远失效。 */
