import { rejectsStreamedAnswer, type AgentEventPayload, type TurnView } from './agentStream';

type PartBase = { key: string; events: AgentEventPayload[]; closed: boolean };
export type TurnTranscriptPart =
  | (PartBase & { kind: 'thinking' })
  | (PartBase & { kind: 'answer'; text: string })
  | (PartBase & { kind: 'tools' });

/** A display projection of durable events. Transport chunks are never new rows. */
export function projectTurnTranscript(
  events: AgentEventPayload[],
  turn: Pick<TurnView, 'assistantText' | 'answerFinal' | 'outcome'>,
): TurnTranscriptPart[] {
  const parts: TurnTranscriptPart[] = [];
  const toolOwners = new Map<string, TurnTranscriptPart>();
  const latestToolOwners = new Map<string, TurnTranscriptPart>();
  let current: TurnTranscriptPart | undefined;
  let pending: AgentEventPayload[] = [];
  let scope = '';
  let waitingForModel = false;
  let completed = false;
  let rejected = false;
  const rejectedParts = new Set<TurnTranscriptPart>();
  let attemptAnswers: Extract<TurnTranscriptPart, { kind: 'answer' }>[] = [];

  function close() {
    if (current) current.closed = true;
    current = undefined;
  }

  function part(kind: TurnTranscriptPart['kind'], event: AgentEventPayload): TurnTranscriptPart {
    if (current?.kind === kind) {
      current.events.push(event);
      return current;
    }
    close();
    const key = `${kind}:${scope}:${pending[0]?.sequence ?? event.sequence}`;
    const next: TurnTranscriptPart = kind === 'answer'
      ? { key, kind, events: [...pending, event], closed: false, text: '' }
      : { key, kind, events: [...pending, event], closed: false };
    current = next;
    pending = [];
    waitingForModel = false;
    parts.push(next);
    if (next.kind === 'answer') attemptAnswers.push(next);
    return next;
  }

  function answer(text: string, event: AgentEventPayload) {
    if (!text) return;
    const target = part('answer', event);
    if (target.kind === 'answer') target.text += text;
  }

  function complete(text: string, event: AgentEventPayload) {
    if (!text) return;
    const joined = attemptAnswers.map(p => p.text).join('');
    if (text === joined) return;
    if (joined && text.startsWith(joined)) {
      answer(text.slice(joined.length), event);
      return;
    }
    const last = attemptAnswers.at(-1);
    const preceding = attemptAnswers.slice(0, -1).map(p => p.text);
    // A completed event may contain the whole attempt, with paragraph separators.
    // Reconcile its final answer in place; do not append the aggregate a second time.
    if (last && preceding.length) {
      for (const separator of ['', '\n\n', '\n']) {
        const prefix = preceding.join(separator) + separator;
        if (text.startsWith(prefix)) {
          last.text = text.slice(prefix.length);
          return;
        }
      }
    }
    if (current?.kind === 'answer') current.text = text;
    else if (last && !current && !waitingForModel) last.text = text;
    else answer(text, event);
  }

  for (const event of [...events].sort((a, b) => a.sequence - b.sequence)) {
    if (event.type === 'run_started' || event.type === 'run_retry') {
      close();
      scope = event.attempt_id ?? event.run_id ?? String(event.sequence);
      pending = [event];
      attemptAnswers = [];
      waitingForModel = true;
      completed = false;
      rejected = false;
    } else if (event.type === 'context_dispatched') {
      close();
      pending = [event];
      waitingForModel = true;
      completed = false;
    } else if (event.type === 'assistant_thinking_delta') {
      part('thinking', event);
    } else if (event.type === 'assistant_message_delta') {
      const text = event.payload?.text_delta;
      if (!completed && !rejected && typeof text === 'string') answer(text, event);
    } else if (event.type === 'assistant_message_completed') {
      complete(typeof event.payload?.text === 'string' ? event.payload.text : '', event);
      completed = true;
      waitingForModel = false;
      close();
    } else if (['tool_requested', 'tool_finished', 'approval_required'].includes(event.type)) {
      const approvals = event.payload?.approvals;
      const ids = typeof event.payload?.tool_call_id === 'string'
        ? [event.payload.tool_call_id]
        : Array.isArray(approvals)
          ? approvals.flatMap(item => item && typeof item.tool_call_id === 'string' ? [item.tool_call_id] : [])
          : [];
      const ownerOf = (id: string) => toolOwners.get(`${scope}:${id}`)
        ?? (event.type !== 'tool_requested' ? latestToolOwners.get(id) : undefined);
      const owners = new Set(ids.map(ownerOf).filter((owner): owner is TurnTranscriptPart => Boolean(owner)));
      if (!ids.length || ids.some(id => !ownerOf(id))) {
        const target = part('tools', event);
        owners.add(target);
        for (const id of ids) if (!ownerOf(id)) {
          toolOwners.set(`${scope}:${id}`, target);
          latestToolOwners.set(id, target);
        }
      }
      // A result can arrive after another block started. Update the original call.
      for (const owner of owners) if (!owner.events.includes(event)) owner.events.push(event);
    } else if (event.type === 'run_waiting' || /^run_(finished|succeeded|failed|canceled|expired|unknown)$/.test(event.type)) {
      if (!completed && rejectsStreamedAnswer(event)) {
        // The timeline also replays deltas independently of the turn's saved text.
        rejected = true;
        for (const item of attemptAnswers) rejectedParts.add(item);
        attemptAnswers = [];
      }
      if (current) current.events.push(event);
      close();
      waitingForModel = false;
    }
  }

  // Row-only recovery and truncated event history still have an authoritative answer.
  if (turn.assistantText && (turn.answerFinal || (!rejected && (turn.outcome !== 'running' || !parts.some(p => p.kind === 'answer'))))) {
    complete(turn.assistantText, { sequence: 0, type: 'row_answer' });
  }
  if (turn.outcome === 'running' && waitingForModel && pending.length) {
    part('thinking', pending.at(-1)!);
  }
  if (turn.outcome !== 'running') for (const item of parts) item.closed = true;
  return rejectedParts.size ? parts.filter(part => !rejectedParts.has(part)) : parts;
}
