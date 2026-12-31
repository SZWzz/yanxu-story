import { useEffect, useState } from 'react';

import type { AgentAttemptUsage, StreamProjection, TurnView } from '../../domain/agentStream';

export interface ComposerMetricsValue {
  tokensPerSecond: number | null;
  cacheHitPercent: number | null;
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

const WIDE_CHAR = /[\u1100-\u115F\u2E80-\uA4CF\uAC00-\uD7A3\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFF60\uFFE0-\uFFE6]/u;

/** Same conservative packing estimate as the backend: wide chars 1, others 0.25. */
function estimateTokens(text: string): number {
  let weighted = 0;
  for (const char of text) weighted += WIDE_CHAR.test(char) ? 1 : 0.25;
  return Math.ceil(weighted);
}

function runningTurn(projection: StreamProjection | undefined): TurnView | null {
  if (!projection) return null;
  for (let index = projection.order.length - 1; index >= 0; index -= 1) {
    const turn = projection.turns[projection.order[index]];
    if (turn?.outcome === 'running') return turn;
  }
  return null;
}

/**
 * Live speed while a turn is streaming: streamed output tokens over elapsed
 * time since the attempt started. Cache hit is not known until the provider
 * reports final usage, so it stays null here.
 */
export function liveMetrics(projection: StreamProjection | undefined, now: number): ComposerMetricsValue | null {
  const turn = runningTurn(projection);
  if (!turn) return null;
  const attempts = [...turn.attempts].sort((left, right) => left.attempt_no - right.attempt_no);
  const attempt = attempts[attempts.length - 1];
  const startedAt = Date.parse(attempt?.started_at ?? attempt?.created_at ?? '');
  if (!Number.isFinite(startedAt)) return null;
  const tokens = estimateTokens(turn.assistantText);
  if (tokens <= 0) return null;
  const elapsedSeconds = Math.max(0.001, (now - startedAt) / 1000);
  return { tokensPerSecond: Math.round(tokens / elapsedSeconds), cacheHitPercent: null };
}

/**
 * Token speed and cache hit rate for the latest turn that reported usage.
 *
 * Speed is output tokens over the attempt's wall-clock duration; cache hit rate
 * is cached prompt tokens over total prompt tokens. Either value stays null
 * when the provider did not report the inputs — never a fabricated 0.
 */
export function composerMetrics(projection: StreamProjection | undefined): ComposerMetricsValue | null {
  if (!projection) return null;
  for (let index = projection.order.length - 1; index >= 0; index -= 1) {
    const turn = projection.turns[projection.order[index]];
    if (!turn) continue;
    const attempts = [...turn.attempts].sort((left, right) => left.attempt_no - right.attempt_no);
    let usage: AgentAttemptUsage | null = null;
    for (let attemptIndex = attempts.length - 1; attemptIndex >= 0; attemptIndex -= 1) {
      if (attempts[attemptIndex]?.usage) {
        usage = attempts[attemptIndex].usage;
        break;
      }
    }
    usage = usage ?? turn.usage;
    if (!usage) continue;

    const output = finiteNumber(usage.output_tokens);
    const duration = finiteNumber(usage.duration_ms);
    const input = finiteNumber(usage.input_tokens);
    const cacheRead = finiteNumber(usage.cache_read_tokens);
    const tokensPerSecond = output !== null && duration !== null && duration > 0
      ? Math.round(output / (duration / 1000))
      : null;
    const cacheHitPercent = cacheRead !== null && input !== null && input > 0
      ? Math.round((cacheRead / input) * 100)
      : null;
    if (tokensPerSecond !== null || cacheHitPercent !== null) {
      return { tokensPerSecond, cacheHitPercent };
    }
  }
  return null;
}

export function ComposerMetrics({ projection }: { projection: StreamProjection | undefined }) {
  const running = runningTurn(projection) !== null;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return undefined;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [running]);
  const previous = composerMetrics(projection);
  const live = running ? liveMetrics(projection, now) : null;
  const metrics = live
    ? { tokensPerSecond: live.tokensPerSecond, cacheHitPercent: previous?.cacheHitPercent ?? null }
    : previous;
  if (!metrics) return null;
  return (
    <span
      data-testid="composer-metrics"
      className="inline-flex min-w-0 items-center gap-1 border-l border-line-soft pl-2 text-meta text-ink-3"
    >
      {metrics.tokensPerSecond !== null ? (
        <span
          className="inline-flex items-center gap-1"
          title={running ? '根据已经生成的文字估算速度' : undefined}
        >
          <span className="font-medium tabular-nums text-ink-2">{metrics.tokensPerSecond}</span>
          <span>tok/s</span>
        </span>
      ) : null}
      {metrics.tokensPerSecond !== null && metrics.cacheHitPercent !== null ? (
        <span className="text-ink-3/40">·</span>
      ) : null}
      {metrics.cacheHitPercent !== null ? (
        <span
          className="inline-flex items-center gap-1"
          title={running ? '本次回答结束后更新模型复用的输入比例' : undefined}
        >
          <span>输入复用</span>
          <span className="font-medium tabular-nums text-ink-2">{metrics.cacheHitPercent}%</span>
        </span>
      ) : null}
    </span>
  );
}
