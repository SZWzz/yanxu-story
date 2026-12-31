import type { AgentEventPayload } from '../../../domain/agentStream';
import { PlanApiError } from '../../../services/plans';

/**
 * Plan 卡的重读游标（AC22）。
 *
 * 只认**现有 session 流**里比上次更靠后的 `plan_changed` 通知；重复序列、迟到事件、
 * 别的会话或非 Plan 事件都不会触发重读。返回新游标与"这次是否要重读"。
 */
export function planRefreshCursor(
  events: readonly AgentEventPayload[],
  after: number,
): { cursor: number; changed: boolean } {
  let cursor = Number.isFinite(after) ? after : 0;
  let changed = false;
  for (const event of events) {
    const sequence = Number(event.sequence);
    if (!Number.isFinite(sequence) || sequence <= cursor) continue;
    cursor = sequence;
    if (event.type === 'plan_changed') changed = true;
  }
  return { cursor, changed };
}

export interface PlanControlFailure {
  /** 面向作者的一句话；超时与普通失败分开说。 */
  notice: string | null;
  error: string | null;
  /** 超时 = 结果未知：必须重读服务端事实，不能猜测成功或失败。 */
  refresh: boolean;
}

/** 控制请求失败的界面语义：超时是「未知」，其余是「失败」。 */
export function planControlFailure(failure: unknown): PlanControlFailure {
  if (failure instanceof PlanApiError && failure.code === 'plan_control_timeout') {
    return {
      notice: '等待超时，操作结果仍不确定。已刷新进度，请先核对。',
      error: null,
      refresh: true,
    };
  }
  return {
    notice: null,
    error: failure instanceof Error ? failure.message : '计划操作失败',
    refresh: false,
  };
}
