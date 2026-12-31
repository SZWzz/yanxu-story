import { useEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import {
  fetchStoryChangesetProposal,
  resolveStoryChangesetProposal,
  validateStoryChangesetProposal,
  type StoryChangesetValidation,
} from '../../services/storyChangesets';
import type { CanonProposal } from '../../services/version';
import { notifyChapterWorkflow, useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { useStoryStore } from '../../state/story';
import { useChapterActions } from '../chapters/ChapterActions';

type ReviewRow = Pick<CanonProposal, 'id' | 'kind' | 'actor' | 'operation_id' | 'status' | 'payload'>;

export function settlementChapter(row: ReviewRow) {
  if (row.kind !== 'story_changeset' || row.actor !== 'continuity:settlement_resync' || row.status !== 'pending') {
    return null;
  }
  return row.operation_id?.match(/^continuity:settlement_resync:([^:]+):[^:]+(?:[:]|$)/)?.[1] ?? null;
}

function asRecord(item: unknown) {
  return item && typeof item === 'object' && !Array.isArray(item) ? item as Record<string, unknown> : null;
}

function fullReview(projectId: string, row: ReviewRow, preview: StoryChangesetValidation) {
  const source = preview.settlement_review;
  const actions = row.payload.actions;
  if (preview.status !== 'valid' || preview.proposal_id !== row.id ||
    !preview.source_fingerprint || preview.source_fingerprint !== row.payload.source_fingerprint ||
    asRecord(row.payload.scope)?.project_id !== projectId ||
    !source || source.chapter_id !== settlementChapter(row) || source.settlement_id !== row.operation_id?.split(':')[3] ||
    typeof source.chapter_title !== 'string' || !Array.isArray(actions) || !actions.length ||
    preview.actions?.length !== actions.length) return null;
  const items = [];
  for (const [index, action] of preview.actions.entries()) {
    const original = asRecord(actions[index]);
    const after = asRecord(action?.after);
    const target = action?.action_id && source.targets?.[action.action_id];
    if (!original || !after || !target || typeof target !== 'string' ||
      original.type !== action.type || original.action_id !== action.action_id) return null;
    if (action.type === 'record_fact' && after.predicate === 'settlement_fact' &&
      after.subject_entity_id === original.subject_entity_id && !after.object_entity_id &&
      typeof after.object_value === 'string' && after.object_value === original.object_value) {
      items.push({ title: '新增事实 · ' + target, value: after.object_value });
    } else if (action.type === 'update_thread_status' && asRecord(action.before)?.status === 'open' &&
      after.thread_id === original.thread_id && after.status === 'resolved' && original.status === 'resolved') {
      items.push({ title: '故事线 · ' + target, value: '进行中 → 已解决' });
    } else return null;
  }
  return { title: source.chapter_title, items };
}

const expired = '提案依据已变化，请查看最新章末回顾，重新生成提案。';
const incomplete = '无法完整核对这份提案，请重新读取。';

export function SettlementProposalReview({ projectId, chapterId, title, row, onResolved, inline }: {
  projectId: string;
  chapterId: string;
  title?: string;
  row: ReviewRow;
  inline?: boolean;
  onResolved?: (notice: string) => void;
}) {
  const navigation = useChapterActions();
  const [revision] = useChapterWorkflowChanges(projectId, 'settlement', chapterId);
  const [retry, setRetry] = useState(0);
  const [review, setReview] = useState<ReturnType<typeof fullReview>>(null);
  const [error, setError] = useState('');
  const [writing, setWriting] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    if (unknown) return;
    let live = true;
    setReview(null);
    setError('');
    void validateStoryChangesetProposal(projectId, row.id).then(result => {
      if (!live) return;
      const checked = result.kind === 'ok' && fullReview(projectId, row, result.value);
      if (checked) setReview(checked);
      else setError(result.kind === 'refused' && result.code === 'validation_expired' ? expired : incomplete);
    }).catch(() => { if (live) setError(incomplete); });
    return () => { live = false; };
  }, [projectId, row, revision, retry, unknown]);

  function finish(adopted: boolean) {
    notifyChapterWorkflow(projectId, adopted ? 'canon' : 'proposal', chapterId);
    if (adopted) {
      const story = useStoryStore.getState();
      if (story.projectId === projectId) void story.load(projectId);
      window.dispatchEvent(new CustomEvent('storyide:story-changed', { detail: { projectId } }));
    }
    if (mounted.current) onResolved?.(adopted ? '已采用设定提案，设定已更新。' : '已驳回设定提案。');
  }

  async function decide(status: 'accepted' | 'rejected') {
    if (writing || unknown || (!review && (status === 'accepted' || error !== expired))) return;
    setWriting(true);
    const result = await resolveStoryChangesetProposal(projectId, row.id, status)
      .catch(() => ({ kind: 'unknown-outcome' } as const));
    if (result.kind === 'ok') return finish(status === 'accepted');
    setWriting(false);
    if (result.kind === 'unknown-outcome') setUnknown(true);
    else {
      setReview(null);
      setError(result.kind === 'refused' && result.code === 'validation_expired' ? expired : '未能处理提案，请重新读取后核对。');
    }
  }

  async function checkResult() {
    if (writing || !unknown) return;
    setWriting(true);
    const result = await fetchStoryChangesetProposal(projectId, row.id).catch(() => null);
    setWriting(false);
    if (result?.kind !== 'ok' || result.value.project_id !== projectId) {
      setError('尚未读到处理结果，请稍后再核对。');
      return;
    }
    if (result.value.status === 'committed') finish(true);
    else if (result.value.status === 'rejected') finish(false);
    else if (result.value.status === 'pending') setUnknown(false);
  }

  return (
    <section data-testid="version-canon-proposal-detail" className="grid min-w-0 gap-3 [overflow-wrap:anywhere]">
      <h2 className="text-body font-semibold text-ink">{review?.title || title || '章末回顾'} · 设定提案</h2>
      {!inline && navigation?.projectId === projectId && (
        <Button size="sm" variant="quiet" className="justify-self-start" onClick={() => navigation.workflow(chapterId, 'continuity')}>
          查看章末回顾
        </Button>
      )}
      {review ? (
        <>
          <p className="text-meta text-ink-2">采用会一次写入以下 {review.items.length} 项变更，保留设定版本。</p>
          <dl className="divide-y divide-line-soft rounded-control border border-line-soft">
            {review.items.map((item, index) => (
              <div key={index} className="grid gap-1 px-3 py-2">
                <dt className="text-meta text-ink-3">{item.title}</dt>
                <dd className="whitespace-pre-wrap text-ui text-ink">{item.value}</dd>
              </div>
            ))}
          </dl>
        </>
      ) : !error && <p role="status" className="text-ui text-ink-2">正在核对回顾和最新正文…</p>}
      {unknown ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-ui text-orange">
          {error || '尚未确认处理结果，请先核对。'}
          <Button size="sm" variant="secondary" disabled={writing} onClick={() => void checkResult()}>核对结果</Button>
        </div>
      ) : (
        <>
          {error && <p role="alert" className="text-ui text-orange">{error}</p>}
          <div className="flex flex-wrap gap-2">
            {review && <Button size="sm" variant="primary" disabled={writing} onClick={() => void decide('accepted')}>
              采用并写入设定
            </Button>}
            {(review || error === expired) && <Button size="sm" variant="quiet" disabled={writing} onClick={() => void decide('rejected')}>
              驳回提案
            </Button>}
            {error && <Button size="sm" variant="secondary" disabled={writing} onClick={() => setRetry(n => n + 1)}>重新读取提案</Button>}
          </div>
        </>
      )}
    </section>
  );
}
