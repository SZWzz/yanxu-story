import { act, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type {
  AgentAttemptUsage,
  AgentAttemptView,
  StreamProjection,
  TurnView,
} from '../../domain/agentStream';
import { ComposerMetrics, composerMetrics, liveMetrics } from './ComposerMetrics';

function projectionWith(usage: AgentAttemptUsage | null): StreamProjection {
  const attempt: AgentAttemptView = {
    id: 'a1',
    turn_id: 't1',
    run_id: 'r1',
    attempt_no: 1,
    trigger: 'author',
    status: 'succeeded',
    retry_of_attempt_id: null,
    usage,
  };
  const turn: TurnView = {
    turnId: 't1',
    outcome: 'succeeded',
    prompt: '',
    assistantText: '',
    answerFinal: true,
    firstSequence: 1,
    errorCode: null,
    errorMessage: null,
    waiting: null,
    attemptCount: 1,
    attempts: [attempt],
    usage: null,
    canRegenerate: false,
    capabilityStatuses: {},
    childRuns: [],
  };
  return {
    lastSequence: 1,
    eventCursor: null,
    eventEpoch: null,
    events: [],
    historyTruncated: false,
    contextState: null,
    turns: { t1: turn },
    order: ['t1'],
    missingFrom: null,
    missingTo: null,
  };
}

function runningProjection(text: string, startedAt: string): StreamProjection {
  const attempt: AgentAttemptView = {
    id: 'a1',
    turn_id: 't1',
    run_id: 'r1',
    attempt_no: 1,
    trigger: 'author',
    status: 'running',
    retry_of_attempt_id: null,
    usage: null,
    started_at: startedAt,
  };
  const turn: TurnView = {
    turnId: 't1',
    outcome: 'running',
    prompt: '',
    assistantText: text,
    answerFinal: false,
    firstSequence: 1,
    errorCode: null,
    errorMessage: null,
    waiting: null,
    attemptCount: 1,
    attempts: [attempt],
    usage: null,
    canRegenerate: false,
    capabilityStatuses: {},
    childRuns: [],
  };
  return { ...projectionWith(null), turns: { t1: turn }, order: ['t1'] };
}

const usage: AgentAttemptUsage = {
  requests: 1,
  tool_calls: 0,
  input_tokens: 1000,
  output_tokens: 1260,
  total_tokens: 2260,
  cost: null,
  price_version: null,
  duration_ms: 10000,
  cache_read_tokens: 960,
};

describe('composer metrics', () => {
  it('computes output token speed and cache hit rate from the latest attempt', () => {
    expect(composerMetrics(projectionWith(usage))).toEqual({
      tokensPerSecond: 126,
      cacheHitPercent: 96,
    });
  });

  it('keeps unreported values unknown instead of showing zero', () => {
    const partial = projectionWith({
      ...usage,
      duration_ms: null,
      cache_read_tokens: null,
    });
    expect(composerMetrics(partial)).toBeNull();
  });

  it('renders the metrics beside the composer dock', () => {
    render(<ComposerMetrics projection={projectionWith(usage)} />);
    const metrics = screen.getByTestId('composer-metrics');
    expect(metrics.textContent).toContain('126');
    expect(metrics.textContent).toContain('tok/s');
    expect(metrics.textContent).toContain('缓存命中');
    expect(metrics.textContent).toContain('96%');
  });

  it('流式回复期间保留上次缓存命中率并说明更新时间', () => {
    const history = projectionWith(usage);
    const live = runningProjection('下一章', new Date(Date.now() - 1000).toISOString());
    render(<ComposerMetrics projection={{
      ...history, order: ['t1', 't2'],
      turns: { ...history.turns, t2: { ...live.turns.t1, turnId: 't2' } },
    }} />);
    const metric = screen.getByTitle('缓存命中率在本次请求结束后更新');
    expect(metric.textContent).toBe('缓存命中96%');
  });

  it('renders only the metric that is known', () => {
    render(<ComposerMetrics projection={projectionWith({
      ...usage,
      duration_ms: 2000,
      cache_read_tokens: null,
    })} />);
    const metrics = screen.getByTestId('composer-metrics');
    expect(metrics.textContent).toContain('630');
    expect(metrics.textContent).toContain('tok/s');
    expect(metrics.textContent).not.toContain('缓存命中');
  });

  it('estimates live speed from streamed text and elapsed time', () => {
    const now = Date.parse('2026-12-15T12:00:00Z');
    const projection = runningProjection('一'.repeat(100), new Date(now - 10_000).toISOString());
    expect(liveMetrics(projection, now)).toEqual({ tokensPerSecond: 10, cacheHitPercent: null });
  });

  it('shows a live speed estimate while a turn is streaming', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-15T12:00:00Z'));
    const projection = runningProjection('一'.repeat(100), new Date(Date.now() - 10_000).toISOString());
    render(<ComposerMetrics projection={projection} />);
    const metrics = screen.getByTestId('composer-metrics');
    expect(metrics.textContent).toContain('10');
    expect(metrics.textContent).toContain('tok/s');
    act(() => { vi.advanceTimersByTime(5000); });
    expect(metrics.textContent).toContain('7');
    vi.useRealTimers();
  });
});
