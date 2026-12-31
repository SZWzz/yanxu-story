import { useEffect, useState } from 'react';
import { newOperationId } from '../../lib/operationId';
import { recoveryStore } from '../../services/recovery';
import type { PendingProposal } from '../../services/version';
import { blueprintEditorIdentity, loadEditorDraft, needsEditorRecovery, useEditorDrafts } from '../blueprint/editorDrafts';
import { adoptBlueprintDraft, fetchBlueprintOperation, rejectBlueprintProposal, saveBlueprintDraft } from '../blueprint/services';
import type { BlueprintCurrent, BlueprintDraftDetail } from '../blueprint/types';
import { useBlueprintStore } from '../blueprint/state';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import { blueprintWriteErrorText } from './versionShared';

export interface ReviewedProposal {
  proposal: PendingProposal;
  draft: BlueprintDraftDetail;
  current: BlueprintCurrent;
}

export function matchesProposal(
  projectId: string, row: PendingProposal, draft: BlueprintDraftDetail, current: BlueprintCurrent,
) {
  const scope = current.scope?.kind === 'book' ? 'book' : 'chapter:' + current.scope?.chapter_id;
  return current.project_id === projectId && scope === row.scope_key && current.content?.kind === row.scope_kind
    && (!current.target_ref?.scope_key || current.target_ref.scope_key === row.scope_key)
    && (!('project_id' in draft) || draft.project_id === projectId)
    && draft.id === row.id && draft.scope_key === row.scope_key && draft.content?.kind === row.scope_kind
    && draft.revision === row.revision && draft.content_hash === row.content_hash
    && row.status === 'proposed' && draft.status === 'proposed';
}

export function proposalIsFresh({ proposal, draft, current }: ReviewedProposal) {
  return proposal.freshness?.state === 'fresh' && draft.freshness?.state === 'fresh'
    && draft.base_content_hash === current.content_hash
    && draft.base_adopted_revision_id === current.adopted_revision_id
    && (proposal.scope_kind === 'book' || draft.base_book_revision_id === current.target_ref.book_revision_id);
}

export function copyReviewedProposal({ current, draft, proposal }: ReviewedProposal) {
  useBlueprintStore.getState().requestCopyToEdit(current.project_id, proposal.scope_key, draft.content, {
    baseContentHash: current.content_hash,
    baseAdoptedRevisionId: current.adopted_revision_id,
    baseBookRevisionId: current.target_ref.book_revision_id,
    reviewRequired: !proposalIsFresh({ current, draft, proposal }),
  });
}

type Decision = 'adopt' | 'reject' | 'save_draft';
export interface PendingDecision {
  project: string;
  scope: string;
  id: string;
  operation: string;
  action: Decision;
  revision: number;
  hash: string;
  baseline: string;
}

const prefix = 'blueprint:suggestion:';
const locks = new Set<string>();
const subscribers = new Set<(project: string, scope: string, settled: boolean) => void>();
function notify(op: PendingDecision, settled: boolean) {
  for (const update of subscribers) update(op.project, op.scope, settled);
}

function validReceipt(op: PendingDecision, receipt: unknown) {
  if (!receipt || typeof receipt !== 'object') return false;
  const value = receipt as Record<string, unknown>;
  if (value.project_id !== op.project || value.operation_id !== op.operation || value.scope_key !== op.scope) return false;
  if (op.action === 'reject') return value.draft_id === op.id && value.status === 'rejected'
    && value.revision === op.revision + 1;
  if (op.action === 'adopt') return value.adopted_from_draft_id === op.id
    && typeof value.revision_id === 'string' && Boolean(value.revision_id) && value.content_hash === op.hash;
  return Boolean(value.draft_id) && value.draft_id !== op.id && value.status === 'editing' && value.revision === 1
    && value.base_content_hash === op.baseline && value.content_hash === op.hash;
}

async function sendDecision(op: PendingDecision, { current, draft }: ReviewedProposal) {
  const guard = { expected_draft_revision: op.revision, operation_id: op.operation };
  if (op.action === 'reject') return rejectBlueprintProposal(op.project, op.id, guard);
  if (op.action === 'adopt') return adoptBlueprintDraft(op.project, {
    ...guard, draft_id: op.id, expected_current_hash: op.baseline,
    expected_adopted_revision_id: current.adopted_revision_id,
  });
  return saveBlueprintDraft(op.project, {
    scope_key: op.scope, content: draft.content, operation_id: op.operation, draft_id: null,
    expected_draft_revision: null, base_content_hash: op.baseline,
    base_adopted_revision_id: current.adopted_revision_id, base_book_revision_id: current.target_ref.book_revision_id,
  });
}

/** Persist only receipt guards before the request. A proposal can disappear
 * from the pending list while its lost receipt still needs checking. */
async function pendingFor(project: string, scope?: string) {
  const records = scope ? [await recoveryStore.load(project, prefix + scope)] : await recoveryStore.list(project);
  return records.flatMap(row => {
    if (!row || row.kind !== 'blueprint' || row.projectId !== project || !row.documentId.startsWith(prefix)) return [];
    const op: PendingDecision = JSON.parse(row.draft);
    if (op.project !== project || !op.operation || !op.id || row.documentId !== prefix + op.scope
      || (scope && scope !== op.scope) || !['reject', 'save_draft', 'adopt'].includes(op.action)) throw Error('invalid receipt guard');
    return [op];
  });
}

function hasEdits(project: string, scope: string) {
  const buffer = useEditorDrafts.getState().read(blueprintEditorIdentity(project, scope));
  return buffer && needsEditorRecovery(buffer);
}

export function useProposalDecisions(project: string, scope?: string) {
  const [pending, setPending] = useState<PendingDecision[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [epoch, setEpoch] = useState(0);
  useEffect(() => {
    let latest = 0;
    const update = (id: string, key: string, settled: boolean) => {
      if (id !== project || (scope && scope !== key)) return;
      const token = ++latest;
      if (settled) setEpoch(v => v + 1);
      void pendingFor(project, scope).then(rows => {
        if (latest === token) setPending(rows);
      }).catch(() => { if (latest === token) setError('无法读取上次操作，请重新打开后核对。'); });
    };
    subscribers.add(update);
    update(project, scope ?? '', false);
    return () => { latest += 1; subscribers.delete(update); };
  }, [project, scope]);

  async function run(op: PendingDecision, detail?: ReviewedProposal) {
    const lock = JSON.stringify([project, op.scope]);
    if (busy || op.project !== project || (scope && op.scope !== scope) || locks.has(lock)) return;
    locks.add(lock);
    setBusy(true);
    setError('');
    let settled = false;
    let recorded = false;
    try {
      const [existing] = await pendingFor(project, op.scope);
      if (!detail) {
        if (existing?.operation !== op.operation) return;
        recorded = true;
        const result = await fetchBlueprintOperation(project, op.operation);
        if (result.kind !== 'ok' || result.value.project_id !== project || result.value.operation_id !== op.operation) return;
        if (result.value.status === 'applied' && result.value.kind === op.action
          && validReceipt(op, result.value.receipt)) settled = true;
        else if (result.value.status !== 'absent') return;
        await recoveryStore.remove(project, prefix + op.scope);
        return settled ? 'applied' : 'absent';
      }
      if (existing || !matchesProposal(project, detail.proposal, detail.draft, detail.current)) return;
      if (op.action === 'adopt') {
        if (!proposalIsFresh(detail)) return;
        const local = await loadEditorDraft(blueprintEditorIdentity(project, op.scope));
        if (local || hasEdits(project, op.scope)) {
          setError('请先保存正在写的手稿，再采用建议。');
          return;
        }
      }
      await recoveryStore.save({
        kind: 'blueprint', projectId: project, path: '', documentId: prefix + op.scope, baseFingerprint: op.baseline,
        draft: JSON.stringify(op), savedAt: new Date().toISOString(),
      });
      recorded = true;
      if (op.action === 'adopt' && hasEdits(project, op.scope)) {
        await recoveryStore.remove(project, prefix + op.scope);
        setError('请先保存正在写的手稿，再采用建议。');
        return;
      }
      const result = await sendDecision(op, detail);
      if (result.kind === 'unknown' || (result.kind === 'ok' && !validReceipt(op, result.value))) return;
      await recoveryStore.remove(project, prefix + op.scope);
      if (result.kind !== 'ok') {
        setError(blueprintWriteErrorText(result, '操作没有完成。'));
        return result.kind === 'conflict' ? 'conflict' : 'refused';
      }
      settled = true;
      return 'applied';
    } catch {
      if (!recorded) setError('无法核对本机草稿，未提交操作，请重新打开后再试。');
    } finally {
      locks.delete(lock);
      setBusy(false);
      if (settled && op.action === 'adopt') notifyChapterWorkflow(project, 'adoption');
      notify(op, settled);
    }
  }

  function decide(detail: ReviewedProposal, action: Decision) {
    const { proposal, current } = detail;
    return run({
      project, scope: proposal.scope_key, action, id: proposal.id, operation: newOperationId(),
      revision: proposal.revision, hash: proposal.content_hash, baseline: current.content_hash,
    }, detail);
  }
  return {
    busy, error, epoch, clearError: () => setError(''), decide, check: (op: PendingDecision) => run(op),
    pending: pending.filter(op => op.project === project && (!scope || op.scope === scope)),
  };
}
