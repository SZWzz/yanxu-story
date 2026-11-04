import type { AgentContextState, AgentEventPayload, StreamProjection } from './agentStream';

export interface ContextUsageEstimate {
  usedTokens: number;
  contextWindow: number;
  estimated: boolean;
  requestDiagnostics?: ContextRequestDiagnostics;
}

export interface ContextRequestDiagnostics {
  messageCount?: number;
  roleCounts?: Record<string, number>;
  toolDefinitionCount?: number;
}

type ContextAnchor = {
  sequence: number;
  usedTokens: number;
  contextWindow: number | null;
  estimated: boolean;
  requestDiagnostics?: ContextRequestDiagnostics;
};

const TERMINAL_EVENTS = new Set(['run_finished', 'run_failed', 'run_canceled', 'run_expired', 'run_unknown']);
const EAST_ASIAN_WIDE = /[\u1100-\u115f\u2329\u232a\u2e80-\uA4cf\uAC00-\uD7a3\uF900-\uFAff\uFE10-\uFE19\uFE30-\uFE6f\uFF00-\uFF60\uFFE0-\uFFE6]/u;

function finiteNonnegative(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
}

function positiveWindow(value: unknown): number | null {
  const number = finiteNonnegative(value);
  return number !== null && number > 0 ? number : null;
}

function estimateTextWeight(value: string): number {
  let weight = 0;
  for (const character of value) weight += EAST_ASIAN_WIDE.test(character) ? 1 : 0.25;
  return weight;
}

function estimateValueWeight(value: unknown): number {
  if (value === null || value === undefined) return 0;
  try {
    const serialized = typeof value === 'string' ? value : JSON.stringify(value);
    return estimateTextWeight(serialized ?? String(value));
  } catch {
    return estimateTextWeight(String(value));
  }
}

function latestRequestBudget(events: AgentEventPayload[], fallbackWindow: number | null): ContextAnchor | null {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event.type !== 'request_budget') continue;
    const estimate = finiteNonnegative(event.payload?.estimated_input_tokens);
    if (estimate === null) return null;
    const rawRoleCounts = event.payload?.input_message_role_counts;
    const roleCounts: Record<string, number> = {};
    if (rawRoleCounts && typeof rawRoleCounts === 'object' && !Array.isArray(rawRoleCounts)) {
      for (const [role, value] of Object.entries(rawRoleCounts)) {
        const count = finiteNonnegative(value);
        if (count !== null) roleCounts[role] = Math.floor(count);
      }
    }
    const messageCount = finiteNonnegative(event.payload?.input_message_count);
    const toolDefinitionCount = finiteNonnegative(event.payload?.tool_definition_count);
    return {
      sequence: event.sequence,
      usedTokens: estimate,
      contextWindow: positiveWindow(fallbackWindow) ?? positiveWindow(event.payload?.context_window),
      estimated: true,
      requestDiagnostics: {
        ...(messageCount === null ? {} : { messageCount: Math.floor(messageCount) }),
        ...(Object.keys(roleCounts).length === 0 ? {} : { roleCounts }),
        ...(toolDefinitionCount === null ? {} : { toolDefinitionCount: Math.floor(toolDefinitionCount) }),
      },
    };
  }
  return null;
}

function latestStoredUsage(projection: StreamProjection, fallbackWindow: number | null): ContextAnchor | null {
  for (let turnIndex = projection.order.length - 1; turnIndex >= 0; turnIndex -= 1) {
    const turn = projection.turns[projection.order[turnIndex]];
    if (!turn) continue;
    const attempts = [...turn.attempts].sort((left, right) => right.attempt_no - left.attempt_no);
    for (const attempt of attempts) {
      const usage = attempt.usage;
      if (!usage) continue;

      const requests = finiteNonnegative(usage.requests);
      const total = finiteNonnegative(usage.total_tokens);
      const input = finiteNonnegative(usage.input_tokens);
      const output = finiteNonnegative(usage.output_tokens);
      const largestInput = finiteNonnegative(usage.max_input_tokens);
      let usedTokens: number | null = null;
      let estimated = true;

      if (requests === 1 && total !== null) {
        usedTokens = total;
        estimated = false;
      } else if (requests === 1 && input !== null && output !== null) {
        usedTokens = input + output;
        estimated = false;
      } else if (largestInput !== null) {
        usedTokens = largestInput;
      } else if (requests === 1 && input !== null) {
        usedTokens = input;
      }
      if (usedTokens === null) continue;

      let sequence = 0;
      for (let index = projection.events.length - 1; index >= 0; index -= 1) {
        const event = projection.events[index];
        if (event.attempt_id === attempt.id && TERMINAL_EVENTS.has(event.type)) {
          sequence = event.sequence;
          break;
        }
      }
      return {
        sequence,
        usedTokens,
        contextWindow: positiveWindow(fallbackWindow),
        estimated,
      };
    }
  }
  return null;
}

function firstEventAfter(events: AgentEventPayload[], sequence: number): number {
  let lower = 0;
  let upper = events.length;
  while (lower < upper) {
    const middle = lower + Math.floor((upper - lower) / 2);
    if (events[middle].sequence <= sequence) lower = middle + 1;
    else upper = middle;
  }
  return lower;
}

function estimateTrailingMessages(events: AgentEventPayload[], afterSequence: number): number {
  let weight = 0;
  let hasAssistantTextDelta = false;
  let completedText = '';

  for (let index = firstEventAfter(events, afterSequence); index < events.length; index += 1) {
    const event = events[index];
    const payload = event.payload ?? {};
    switch (event.type) {
      case 'run_queued':
        if (typeof payload.prompt === 'string') weight += estimateTextWeight(payload.prompt);
        break;
      case 'assistant_message_delta':
        if (typeof payload.text_delta === 'string') {
          weight += estimateTextWeight(payload.text_delta);
          hasAssistantTextDelta = true;
        }
        break;
      case 'assistant_thinking_delta':
        if (typeof payload.thinking_delta === 'string') weight += estimateTextWeight(payload.thinking_delta);
        break;
      case 'tool_requested':
        weight += estimateValueWeight({ tool_name: payload.tool_name, args: payload.args });
        break;
      case 'tool_finished':
        weight += estimateValueWeight(payload.result ?? payload.error);
        break;
      case 'assistant_message_completed':
        if (!hasAssistantTextDelta && typeof payload.text === 'string') completedText = payload.text;
        break;
      default:
        break;
    }
  }

  if (completedText) weight += estimateTextWeight(completedText);
  return Math.ceil(weight);
}

/**
 * Extend the server's last measured request with durable messages produced after
 * that dispatch. The server value remains the anchor; this only projects text,
 * thinking and tool results that will be available to a later request.
 */
export function projectContextUsage(
  projection: StreamProjection | undefined,
  contextState: AgentContextState | null | undefined,
): { usedTokens: number | null; contextWindow: number | null; state: AgentContextState['state'] } | null {
  if (!contextState) return null;
  const contextWindow = positiveWindow(contextState.context_window);
  const baseTokens = finiteNonnegative(contextState.used_input_tokens);
  if (baseTokens === null) return { usedTokens: null, contextWindow, state: 'unknown' };
  if (!projection || !contextState.model_request_id) {
    return { usedTokens: baseTokens, contextWindow, state: contextState.state };
  }

  const requestBudget = [...projection.events].reverse().find((event) => {
    if (event.type !== 'request_budget') return false;
    const payload = event.payload ?? {};
    const embeddedState = payload.context_state;
    const embeddedRequestId = embeddedState && typeof embeddedState === 'object' && !Array.isArray(embeddedState)
      ? (embeddedState as Record<string, unknown>).model_request_id
      : null;
    const eventRequestId = typeof payload.model_request_id === 'string'
      ? payload.model_request_id
      : embeddedRequestId;
    return eventRequestId === contextState.model_request_id;
  });
  if (!requestBudget) return { usedTokens: null, contextWindow, state: 'unknown' };

  const hasMissingTail = (
    projection.missingFrom !== null && projection.missingFrom > requestBudget.sequence
  ) || (
    projection.missingTo !== null && requestBudget.sequence < projection.missingTo
  ) || (
    projection.historyTruncated && projection.lastSequence > requestBudget.sequence
  );
  if (hasMissingTail) return { usedTokens: null, contextWindow, state: 'unknown' };

  const appendedTokens = estimateTrailingMessages(projection.events, requestBudget.sequence);
  return {
    usedTokens: baseTokens + appendedTokens,
    contextWindow,
    state: appendedTokens > 0 ? 'projected' : contextState.state,
  };
}

/** Estimate current context from the latest full request estimate plus messages produced since. */
export function estimateContextUsage(
  projection: StreamProjection | undefined,
  fallbackWindow: number | null,
  invalidatedAtSequence: number | null = null,
): ContextUsageEstimate | null {
  if (!projection) return null;

  const requestBudgetAnchor = latestRequestBudget(projection.events, fallbackWindow);
  const storedUsageAnchor = latestStoredUsage(
    projection,
    positiveWindow(fallbackWindow) ?? requestBudgetAnchor?.contextWindow ?? null,
  );
  // A completed single-request attempt has an exact provider-reported input+output
  // total. Multi-request attempts retain the per-request budget anchor instead of
  // summing usage from different prompts into a fictitious context size.
  const anchor = storedUsageAnchor && !storedUsageAnchor.estimated
    && (requestBudgetAnchor === null || storedUsageAnchor.sequence > requestBudgetAnchor.sequence)
    ? storedUsageAnchor
    : requestBudgetAnchor ?? storedUsageAnchor;
  if (!anchor || anchor.contextWindow === null) return null;
  if (invalidatedAtSequence !== null && anchor.sequence <= invalidatedAtSequence) return null;

  // A missing event after the anchor means the visible transcript is incomplete. The
  // request estimate still covers everything before it, but the trailing messages are unknown.
  if (projection.missingTo !== null && anchor.sequence < projection.missingTo) return null;

  return {
    usedTokens: anchor.usedTokens + estimateTrailingMessages(projection.events, anchor.sequence),
    contextWindow: anchor.contextWindow,
    estimated: anchor.estimated || firstEventAfter(projection.events, anchor.sequence) < projection.events.length,
    requestDiagnostics: anchor.requestDiagnostics ?? requestBudgetAnchor?.requestDiagnostics,
  };
}
