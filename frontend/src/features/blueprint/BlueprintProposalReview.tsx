import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchBlueprintDraft, fetchBlueprintDrafts, rejectBlueprintProposal } from './services';
import type { BlueprintContent, BlueprintCurrent, BlueprintDraftSummary } from './types';

export type ProposalSummary = { status: 'loading' | 'failed' } | { status: 'ready'; count: number; hasMore: boolean };

/**
 * AI 提案一览（B07）。
 *
 * 这里**只**做三件事：列出 `proposed` 提案、把某一份复制成手工工作副本、拒绝某一份。
 *
 * 不做的事：不自动采用、不静默替换作者正在写的工作副本、不做第二套合并算法。整份采用或
 * 「调整后再采用」都在编辑器里完成 —— 那边只有一条采用路径。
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

  const freshLabel = (proposal: BlueprintDraftSummary) => {
    const state = proposal.freshness?.state ?? 'fresh';
    if (state === 'fresh') return '基于当前版本';
    if (state === 'stale') return '基础版本已变化';
    return '来源无法核验';
  };

  return (
    <section aria-label="AI 提案" className="mt-2 rounded-control border border-line p-2" data-testid="blueprint-proposals">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-ui font-semibold text-ink">AI 提案</h3>
        <span className="text-ui text-ink-3">
          {proposals === null ? '正在读取…' : proposals.length ? `${proposals.length} 份待处理提案` : '没有待处理提案'}
        </span>
        <Button className="ml-auto" size="sm" variant="quiet" onClick={() => { void load(); }}>刷新提案</Button>
      </div>
      {proposals?.length ? (
        <ul className="mt-1">
          {proposals.map((proposal) => (
            <li
              key={proposal.id}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-1.5 text-ui first:border-t-0"
            >
              <span className="min-w-0 flex-1 truncate text-ink">
                {proposal.id} · {proposal.source?.kind ?? '来源未标注'}
              </span>
              <span className="text-ink-3">{freshLabel(proposal)}</span>
              <span className="text-ink-3">{proposal.updated_at}</span>
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => { void copyToEdit(proposal); }}>
                以此提案编辑
              </Button>
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => { void reject(proposal); }}>
                拒绝提案
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="mt-1 text-meta text-ink-3">AI 只会提出提案；采用由你在编辑器里明确完成。</p>
      {message ? <p role="status" className="mt-1 text-ui text-ink-2">{message}</p> : null}
    </section>
  );
}
