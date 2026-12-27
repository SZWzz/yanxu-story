import { useState } from 'react';

import { Button } from '../../../components/ui/Button';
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
      className="ml-1"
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
  applied: '已落地',
  failed: '失败',
  outcome_unknown: '结果未知',
  reconciled: '已对账',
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
export function UnknownRecovery({
  projectId,
  sessionId,
  turn,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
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
    setReadDetail(result.kind === 'not-found' ? '这一回合已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail);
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
        `已按服务端证据对账：${applied ? '已经落地' : '没有落地'}。这条结论来自只读核对工具，不是点击本身。`,
      );
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`未核对：${result.detail}。这一笔仍是结果未知。`);
      return;
    }
    setVerdict(
      `未核对：${
        result.kind === 'not-found' ? '这一笔记录已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail
      }。这一笔仍是结果未知。`,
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
      setVerdict(`已对账为${decision === 'applied' ? '已经落地' : '没有落地'}（服务端已核对目标证据）`);
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`未对账：服务端核对目标后证不上这个判定（${result.detail}）。这一笔仍是结果未知。`);
      return;
    }
    setVerdict(
      `未对账：${
        result.kind === 'not-found' ? '这一笔记录已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail
      }。不能确定账本有没有动，请重新读一次落盘记录。`,
    );
  }

  return (
    <div className="flex flex-col gap-1 rounded-control bg-orange-tint px-2 py-1.5 text-ui text-ink">
      <p role="status">
        服务端没有确认这一版是否落地。重试可能造成第二次写入，所以这里不提供重试；
        先看这一笔登记了什么，再由作者判定它有没有落地。
        <CopyDiagnosticsButton projectId={projectId} sessionId={sessionId} turn={turn} />
      </p>

      {phase === 'idle' || phase === 'loading' ? (
        <Button size="xs" variant="quiet" className="self-start" disabled={phase === 'loading'} onClick={() => void open()}>
          {phase === 'loading' ? '读取落盘记录…' : '查这一笔的落盘记录'}
        </Button>
      ) : null}

      {phase === 'failed' ? (
        <p data-testid="operation-read-failed" className="text-red">
          读取落盘记录失败：{readDetail}
          <Button size="xs" variant="quiet" className="ml-1" onClick={() => void open()}>
            再读一次
          </Button>
        </p>
      ) : null}

      {phase === 'ready' ? (
        <ul className="flex flex-col gap-1" data-testid="operation-list">
          {operations.length === 0 ? (
            <li className="text-ink-2">这一回合没有登记任何落盘操作，因此也没有可判定的写入。</li>
          ) : null}
          {operations.map((row) => (
            <li key={row.operation_id} className="flex flex-col gap-1">
              <span className="font-medium text-ink" title={row.tool_name}>{toolDisplayLabel(row.tool_name)}</span>
              {row.preview?.target ? <span className="break-all">{row.preview.target}</span> : null}
              {row.preview?.summary ? <span className="text-ink-2">{row.preview.summary}</span> : null}
              <span>
                {OPERATION_STATUS[row.status] ?? row.status}
                {row.preview?.mcp_binding?.kind === 'mcp' && row.status === 'outcome_unknown' ? (
                  externalVerification(row).available ? (
                    <Button
                      size="xs"
                      variant="quiet"
                      className="ml-1"
                      disabled={pendingId !== null}
                      onClick={() => void verifyExternally(row)}
                    >
                      核对服务端证据
                    </Button>
                  ) : (
                    <span className="ml-1 text-ink-3">
                      外部操作：项目未配置核对证据，这一笔保持结果未知
                    </span>
                  )
                ) : null}
                {RECONCILABLE_TOOLS.has(row.tool_name) && row.status === 'outcome_unknown' ? (
                  <span className="ml-1 inline-flex gap-1">
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={pendingId !== null}
                      onClick={() => void decide(row, 'applied')}
                    >
                      已经落地
                    </Button>
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={pendingId !== null}
                      onClick={() => void decide(row, 'not_applied')}
                    >
                      没有落地
                    </Button>
                  </span>
                ) : row.preview?.mcp_binding?.kind !== 'mcp' && row.status === 'outcome_unknown' ? (
                  <span className="ml-1 text-ink-3">
                    暂不支持自动核对，请先前往对应正文或资料页面确认当前状态后再决定是否重新操作。
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {verdict ? (
        <p data-testid="reconcile-result" className="text-ink-2">
          {verdict}
        </p>
      ) : null}
    </div>
  );
}

/** 回复正文的排版面：15px、1.75 行距（`text-body`）、行长由 `--answer-max` 收（实测在浏览器门里量）。 */
/** `?? []` 每次渲染都是新数组，会让 `memo` 永远失效。 */
