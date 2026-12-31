import { useState } from 'react';
import { Button } from '../../components/ui/Button';
import { fetchStoryChangesetProposal, type StoryChangesetProposal } from '../../services/storyChangesets';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import { useChapterActions } from '../chapters/ChapterActions';
import { settlementChapter, SettlementProposalReview } from '../version/SettlementProposalReview';
import { proposeCanonFromSettlement } from './services';
import type { ChapterSettlementRecord } from './types';

type Result = Awaited<ReturnType<typeof proposeCanonFromSettlement>>;

function ReviewHere({ projectId, chapterId, settlementId, proposalId }: {
  projectId: string; chapterId: string; settlementId: string; proposalId: string;
}) {
  const [row, setRow] = useState<StoryChangesetProposal | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'failed'>('idle');
  const open = async () => {
    setState('loading');
    const result = await fetchStoryChangesetProposal(projectId, proposalId).catch(() => null);
    const proposal = result?.kind === 'ok' ? result.value : null;
    if (!proposal || proposal.project_id !== projectId || proposal.operation_id?.split(':')[3] !== settlementId) {
      setState('failed');
      return;
    }
    if (proposal.status === 'committed' || proposal.status === 'rejected') {
      notifyChapterWorkflow(projectId, proposal.status === 'committed' ? 'canon' : 'proposal', chapterId);
      return;
    }
    if (settlementChapter(proposal) !== chapterId) {
      setState('failed');
      return;
    }
    setRow(proposal);
    setState('idle');
  };
  if (row) return (
    <SettlementProposalReview inline projectId={projectId} chapterId={chapterId} row={row} />
  );
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="xs" variant="secondary" disabled={state === 'loading'} onClick={() => void open()}>
        {state === 'loading' ? '正在读取提案…' : '就地审阅'}
      </Button>
      {state === 'failed' && <p role="alert" className="text-meta text-orange">无法核对这份设定提案，请重试或刷新回顾。</p>}
    </div>
  );
}

export function SettlementProposal({
  projectId, chapterId, record, disabled, onOpenProposalLink, onStaged,
}: {
  projectId: string;
  chapterId: string;
  record: ChapterSettlementRecord | null;
  disabled?: boolean;
  onStaged: () => void;
  onOpenProposalLink?: (link: string) => void;
}) {
  const navigation = useChapterActions();
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Result | null>(null);
  if (!record || record.project_id !== projectId || record.chapter_id !== chapterId) {
    return <p className="text-meta text-ink-2">请先生成本章的章末回顾。</p>;
  }
  if (record.freshness?.state !== 'fresh') {
    return <p role="status" data-testid="canon-sync-stale-guidance" className="text-meta text-orange">
      正文已改动，请先重新生成章末回顾，再同步设定。
    </p>;
  }
  if (!record.payload.new_facts?.length && !record.payload.resolved_threads?.length) {
    return <p className="text-meta text-ink-2">这份回顾里没有需要更新的设定。</p>;
  }
  const settlementId = record.id;
  const propose = async () => {
    if (busy || disabled || !settlementId) return;
    setBusy(true);
    setOutcome(null);
    const result = await proposeCanonFromSettlement(projectId, chapterId, settlementId);
    setBusy(false);
    if (result.kind === 'ok' && result.settlement_id !== settlementId) {
      setOutcome({ kind: 'failed', code: 'stale', message: '回顾已变化，请刷新后重新核对。' });
      return;
    }
    if (result.kind === 'ok' && result.proposal) onStaged();
    setOutcome(result);
  };
  const staged = outcome?.kind === 'ok' ? outcome : null;
  const proposal = staged ? staged.proposal : record.canon_proposal;
  const proposalId = proposal?.status === 'pending' ? proposal.proposal_id : null;
  const committed = proposal?.status === 'committed';
  const remaining = committed && !staged ? record.canon_proposal?.remaining_count : 0;
  const unmatchedItems = staged?.unmatched_items ?? [];
  const open = proposalId && (onOpenProposalLink || navigation?.projectId === projectId) ? () => {
    if (onOpenProposalLink) onOpenProposalLink('yanxu://version/proposals?proposal=' + encodeURIComponent(proposalId));
    else navigation?.open({ kind: 'version-proposals', proposalId });
  } : undefined;
  return (
    <div className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {staged || proposal ? (
          <p role="status" data-testid="canon-sync-notice" className="text-meta text-ink-2">
            {proposalId ? '设定提案待作者采用，设定尚未修改。'
              : remaining ? `已采用部分设定，仍有 ${remaining} 项可继续核对。`
              : committed ? '已采用并更新设定。'
              : proposal?.status === 'rejected' ? '已驳回设定提案。'
              : staged?.message || '暂时无法判断该更新哪些设定，请核对未匹配的内容。'}
          </p>
        ) : <p className="text-meta text-ink-2">把新增事实或已收束的线索整理成提案，审阅采用后才更新设定。</p>}
        {open ? (
          <Button size="xs" variant="quiet" data-testid="canon-sync-proposal-link" onClick={open}>
            前往待审提案
          </Button>
        ) : (!committed || !!remaining) && !proposalId && (
          <Button size="xs" variant="secondary" disabled={disabled || busy} onClick={() => void propose()}>
            {busy ? '正在整理提案…' : '生成设定提案'}
          </Button>
        )}
      </div>
      {proposalId && !disabled && (
        <ReviewHere key={proposalId} projectId={projectId} chapterId={chapterId} settlementId={settlementId} proposalId={proposalId} />
      )}
      {unmatchedItems.length > 0 ? (
        <details
          open={!proposalId}
          data-testid="canon-sync-unmatched-list"
          className="rounded-control border border-orange/30 bg-inset px-2.5 py-2 text-meta"
        >
          <summary className="cursor-pointer font-medium text-orange">
            未匹配项（{unmatchedItems.length} 项）
          </summary>
          <ul className="mt-2 grid gap-1 text-ink-2">
            {unmatchedItems.map((item, idx) => (
              <li key={`${item.kind}:${item.text}:${idx}`} className="flex flex-wrap items-baseline gap-2">
                <span className="rounded-chip border border-line bg-surface px-1.5 py-0.5 text-meta text-ink-2">
                  {item.kind === 'new_fact' ? '新事实' : '已收束线索'}
                </span>
                <span className="text-ink">{item.text}</span>
                {item.message || item.reason ? (
                  <span className="text-ink-3">（{item.message || item.reason}）</span>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {outcome && outcome.kind !== 'ok' && (
        <p role="alert" data-testid="canon-sync-error" className="text-meta text-orange">
          {outcome.kind === 'unauthorized' ? '登录状态已失效，无法生成设定提案。' : outcome.message}
        </p>
      )}
    </div>
  );
}
