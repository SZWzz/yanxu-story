import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { adoptBlueprintDraft, fetchBlueprintDraft, fetchBlueprintDrafts, rejectBlueprintProposal } from './services';
import type { BlueprintContent, BlueprintCurrent, BlueprintDraftSummary } from './types';

export type ProposalSummary = { status: 'loading' | 'failed' } | { status: 'ready'; count: number; hasMore: boolean };

/**
 * AI 提案一览（B07）。
 *
 * 提案仍是待审稿件；只有作者点击「采用提案」才会走服务端 CAS 并替换当前蓝图。
 * 作者也可以先复制到编辑器调整，或拒绝提案。
 */

function newOperationId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `op_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

export function BlueprintProposalReview({
  projectId,
  scopeKey,
  current,
  onCopyToEdit,
  onRefresh,
  onSummary,
}: {
  projectId: string;
  scopeKey: string;
  current: BlueprintCurrent;
  /** 复制成手工副本：返回 null 表示已建立，返回字符串是给作者看的拒绝原因。 */
  onCopyToEdit: (content: BlueprintContent) => Promise<string | null>;
  onRefresh: () => void;
  onSummary?: (summary: ProposalSummary) => void;
}) {
  const [proposals, setProposals] = useState<BlueprintDraftSummary[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [unknownAdoptionId, setUnknownAdoptionId] = useState<string | null>(null);

  const load = async () => {
    onSummary?.({ status: 'loading' });
    const result = await fetchBlueprintDrafts(projectId, scopeKey, { limit: 50 });
    if (result.kind !== 'ok') {
      setProposals([]);
      setMessage(result.kind === 'unauthorized' ? '需要登录才能读取 AI 提案。' : 'AI 提案读取失败。');
      onSummary?.({ status: 'failed' });
      return;
    }
    const pending = result.value.items.filter((item) => item.status === 'proposed');
    setProposals(pending);
    onSummary?.({ status: 'ready', count: pending.length, hasMore: result.value.has_more });
    setMessage(null);
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, scopeKey, current.adopted_revision_id]);

  const copyToEdit = async (proposal: BlueprintDraftSummary) => {
    setBusy(true);
    setMessage(null);
    const detail = await fetchBlueprintDraft(projectId, proposal.id);
    setBusy(false);
    if (detail.kind !== 'ok') {
      setMessage('提案内容读取失败；可以先拒绝或稍后重试。');
      return;
    }
    const refusal = await onCopyToEdit(detail.value.content);
    setMessage(refusal ?? '已复制为手工工作副本；保存后会写成新的 manual 草稿，提案本身不变。');
  };

  const reject = async (proposal: BlueprintDraftSummary) => {
    setBusy(true);
    setMessage(null);
    const result = await rejectBlueprintProposal(projectId, proposal.id, {
      expected_draft_revision: proposal.revision,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind === 'ok') {
      onRefresh();
      await load();
      setMessage('提案已拒绝并保留在历史里；当前采用版本未改变。');
      return;
    }
    setMessage(result.kind === 'conflict'
      ? `拒绝被拒绝：${result.message}`
      : result.kind === 'unknown'
        ? `拒绝结果未知（${result.detail}）；先核对再决定。`
        : result.kind === 'unauthorized'
          ? '需要登录才能拒绝提案。'
          : '提案不存在或不可见。');
  };

  const adopt = async (proposal: BlueprintDraftSummary) => {
    setBusy(true);
    setMessage(null);
    const result = await adoptBlueprintDraft(projectId, {
      draft_id: proposal.id,
      expected_draft_revision: proposal.revision,
      expected_current_hash: current.content_hash,
      expected_adopted_revision_id: current.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setBusy(false);

    if (result.kind === 'ok') {
      setUnknownAdoptionId(null);
      onRefresh();
      await load();
      setMessage('提案已采用；当前蓝图已更新。');
      return;
    }

    if (result.kind === 'conflict') onRefresh();
    if (result.kind === 'unknown') {
      setUnknownAdoptionId(proposal.id);
      onRefresh();
    }
    setMessage(result.kind === 'conflict'
      ? `采用未完成：${result.message}`
      : result.kind === 'unknown'
        ? `采用结果未知（${result.detail}）；请核对当前蓝图后再决定，不要重复提交。`
        : result.kind === 'unauthorized'
          ? '需要登录才能采用提案。'
          : result.kind === 'refused'
            ? `采用被拒绝：${result.message}`
            : '提案不存在或已处理；请刷新列表。');
  };

  const freshLabel = (proposal: BlueprintDraftSummary) => {
    const state = proposal.freshness?.state ?? 'fresh';
    if (state === 'fresh') return '基于当前版本';
    if (state === 'stale') return '基础版本已变化';
    return '来源无法核验';
  };

  const timestampLabel = (value: string) => {
    const timestamp = new Date(value);
    if (Number.isNaN(timestamp.getTime())) return value;
    return new Intl.DateTimeFormat('zh-CN', {
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    }).format(timestamp);
  };

  const refresh = async () => {
    setUnknownAdoptionId(null);
    await load();
    onRefresh();
  };

  return (
    <section aria-label="AI 提案" className="mt-2 rounded-control border border-line bg-surface p-3" data-testid="blueprint-proposals">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-ui font-semibold text-ink">AI 提案</h3>
        <span className="rounded-chip bg-field px-2 py-0.5 text-meta text-ink-2">
          {proposals === null ? '读取中' : `${proposals.length}${proposals.length === 50 ? '+' : ''} 份待处理`}
        </span>
        <Button className="ml-auto" size="sm" variant="quiet" disabled={busy} onClick={() => { void refresh(); }}>刷新</Button>
      </header>
      {proposals?.length ? (
        <ul className="mt-3 flex flex-col gap-2">
          {proposals.map((proposal) => (
            <li
              key={proposal.id}
              className="rounded-control border border-line-soft bg-page-v2 p-3"
            >
              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-medium text-ink">待你确认</span>
                <span className="min-w-0 truncate font-mono text-meta text-ink-3" title={proposal.id}>{proposal.id}</span>
                <span className="ml-auto text-meta text-ink-3" title={proposal.updated_at}>{timestampLabel(proposal.updated_at)}</span>
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-ink-3">
                <span>{freshLabel(proposal)}</span>
                {proposal.freshness?.reason ? <span>· {proposal.freshness.reason}</span> : null}
                <span>· {proposal.source?.kind ?? '来源未标注'}</span>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Button size="sm" variant="accent" disabled={busy || unknownAdoptionId === proposal.id} onClick={() => { void adopt(proposal); }}>
                  {busy ? '正在处理…' : unknownAdoptionId === proposal.id ? '先核对结果' : '采用提案'}
                </Button>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => { void copyToEdit(proposal); }}>
                  以此提案编辑
                </Button>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => { void reject(proposal); }}>
                  拒绝提案
                </Button>
              </div>
            </li>
          ))}
        </ul>
      ) : proposals !== null ? <p className="mt-3 rounded-control bg-page-v2 px-3 py-2 text-ui text-ink-3">没有待处理提案。</p> : null}
      {message ? <p role="status" className="mt-2 text-ui text-ink-2">{message}</p> : null}
    </section>
  );
}
