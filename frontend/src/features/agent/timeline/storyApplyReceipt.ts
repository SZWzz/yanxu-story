import type { AgentEventPayload } from '../../../domain/agentStream';
import { recordValue } from './eventProjection';

export function businessId(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const candidate = value.trim();
  return candidate && candidate.length <= 240 && !/[\u0000-\u001f\u007f]/.test(candidate) ? candidate : null;
}

export function readApplyReceipt(result: unknown) {
  const receipt = recordValue(recordValue(result).business_result);
  if (receipt.schema_version !== 1 || receipt.kind !== 'story_proposal_apply') return null;
  const applied: unknown[] = Array.isArray(receipt.applied) ? receipt.applied.slice(0, 64) : [];
  const failedItems: unknown[] = Array.isArray(receipt.failed) ? receipt.failed.slice(0, 64) : [];
  const notAttemptedIds: unknown[] = Array.isArray(receipt.not_attempted_proposal_ids)
    ? receipt.not_attempted_proposal_ids.slice(0, 64) : [];
  const committed = applied.filter(item => recordValue(item).status === 'committed').length;
  const already = applied.filter(item => recordValue(item).status === 'already_committed').length;
  const failed = failedItems.length;
  const notAttempted = notAttemptedIds.length;
  const requested = committed + already + failed + notAttempted;
  const verified = requested > 0 && requested <= 64 && receipt.requested_count === requested
    && receipt.committed_count === committed && receipt.already_committed_count === already
    && receipt.failed_count === failed && receipt.not_attempted_count === notAttempted
    && applied.length === committed + already
    && Array.isArray(receipt.applied) && receipt.applied.length === applied.length
    && Array.isArray(receipt.failed) && receipt.failed.length === failed
    && Array.isArray(receipt.not_attempted_proposal_ids) && receipt.not_attempted_proposal_ids.length === notAttempted;
  const complete = verified && receipt.state === 'complete' && receipt.complete === true && !failed && !notAttempted;
  const partial = verified && receipt.state === 'partial' && receipt.complete === false && failed + notAttempted > 0;
  const nextId = partial ? businessId(recordValue(failedItems[0]).proposal_id) ?? businessId(notAttemptedIds[0]) : null;
  const summary = partial
    ? `新写入 ${committed} 项，之前已采用 ${already} 项，${failed} 项失败，${notAttempted} 项未尝试。`
    : complete ? `新写入 ${committed} 项，之前已采用 ${already} 项。` : '请核对故事资料与修改记录后再继续。';
  return { complete, partial, summary, applied, failedItems, notAttemptedIds, nextId };
}

export type ApplyReceipt = NonNullable<ReturnType<typeof readApplyReceipt>>;

/** Consult durable results from this attempt only. Never infer commits from model text. */
export function unsettledApplies(events: AgentEventPayload[]): ApplyReceipt[] {
  const results: ApplyReceipt[] = [];
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i];
    if (event.type === 'run_started' || event.type === 'run_queued' || event.type === 'run_retry') break;
    if (event.type !== 'tool_finished' || event.payload?.tool_name !== 'apply_story_proposals') continue;
    const receipt = readApplyReceipt(event.payload.result);
    if (receipt && !receipt.complete) results.unshift(receipt);
  }
  return results;
}
