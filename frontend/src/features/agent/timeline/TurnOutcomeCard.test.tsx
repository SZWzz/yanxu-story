import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { TurnView } from '../../../domain/agentStream';
import { TurnOutcomeCard } from './TurnOutcomeCard';

function makeTurn(overrides: Partial<TurnView> = {}): TurnView {
  return {
    turnId: 't1',
    firstSequence: 1,
    prompt: '续写下一段',
    assistantText: '',
    answerFinal: false,
    outcome: 'failed',
    errorCode: 'provider_timeout',
    errorMessage: '模型服务超时',
    attemptCount: 1,
    attempts: [],
    usage: null,
    waiting: null,
    capabilityStatuses: {},
    childRuns: [],
    canRegenerate: false,
    ...overrides,
  };
}

describe('TurnOutcomeCard', () => {
  it.each([
    '模型服务只返回了错误提示，未生成可用的内容。请稍后重新生成。',
    '模型返回的有效分支少于 2 条。',
  ])('keeps the specific invalid reply reason outside the folded diagnostics: %s', (reason) => {
    const errorMessage = reason + '（诊断：provider=test；model=demo）';
    render(
      <TurnOutcomeCard
        isLatestTurn
        projectId="alpha"
        sessionId="s1"
        turn={makeTurn({ errorCode: 'provider_invalid_output', errorMessage })}
        finished
        retryNeedsReview={false}
        onCompressContext={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(screen.getByText(reason).closest('details')).toBeNull();
    expect(screen.getByText(errorMessage).closest('details')?.open).toBe(false);
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy();
  });

  it('renders failure category badge, readable message, primary recovery action, and diagnostics drawer', () => {
    const onRetry = vi.fn();
    render(
      <TurnOutcomeCard
        isLatestTurn
        projectId="alpha"
        sessionId="s1"
        turn={makeTurn({ attemptCount: 2 })}
        finished
        retryNeedsReview={false}
        onCompressContext={vi.fn()}
        onRetry={onRetry}
      />,
    );

    expect(screen.getByText('失败')).toBeTruthy();
    expect(screen.getByText('响应超时')).toBeTruthy();
    expect(screen.getByText('第 2 次尝试')).toBeTruthy();
    expect(screen.getByText('模型服务超时，请稍后重试。')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    const summary = screen.getByText('错误诊断');
    const details = summary.closest('details');
    expect(details?.open).toBe(false);
    expect(screen.getByText('provider_timeout')).toBeTruthy();
    expect(screen.getByRole('button', { name: '复制诊断信息' })).toBeTruthy();
  });

  it('offers context compression for context overflow and hides duplicate copy button on unknown outcome', () => {
    const onCompress = vi.fn();
    const { rerender } = render(
      <TurnOutcomeCard
        isLatestTurn
        projectId="alpha"
        sessionId="s1"
        turn={makeTurn({ errorCode: 'provider_context_overflow', errorMessage: 'too long' })}
        finished
        retryNeedsReview={false}
        onCompressContext={onCompress}
        onRetry={vi.fn()}
      />,
    );

    expect(screen.getByText('内容过长')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '整理对话' }));
    expect(onCompress).toHaveBeenCalledTimes(1);

    rerender(
      <TurnOutcomeCard
        isLatestTurn
        projectId="alpha"
        sessionId="s1"
        turn={makeTurn({ outcome: 'unknown', errorCode: 'service_restarted', errorMessage: '' })}
        finished
        retryNeedsReview={false}
        onCompressContext={onCompress}
        onRetry={vi.fn()}
      >
        <p>embedded recovery</p>
      </TurnOutcomeCard>,
    );

    expect(screen.getByText('embedded recovery')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
    expect(screen.queryByRole('button', { name: '复制诊断信息' })).toBeNull();
  });
});
