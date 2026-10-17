import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';

import { Timeline, streamLabel } from './Timeline';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore, type ArtifactsState } from '../../state/artifacts';
import type { AgentArtifactRow, AgentOperationRow, ReconcileResult } from '../../services/agent';
import { fetchTurnOperations, reconcileOperation, resolveInteraction, retryTurn } from '../../services/agent';
import { emptyProjection, reduceTimeline, type AgentEventPayload } from '../../domain/agentStream';
import { fetchLatestNarrativeReviewReport } from '../../services/story';

vi.mock('../../services/agent', () => ({
  fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
  fetchArtifactPage: vi.fn(async () => ({ kind: 'ok', artifacts: [], nextCursor: null, hasMore: false })),
  fetchArtifact: vi.fn(async () => ({ kind: 'not-found' })),
  reviseArtifact: vi.fn(async () => ({ kind: 'ok', artifact: {} })),
  fetchTimeline: vi.fn(),
  createSession: vi.fn(),
  patchSession: vi.fn(),
  setAuthorizationMode: vi.fn(),
  sendMessage: vi.fn(),
  cancelTurn: vi.fn(),
  retryTurn: vi.fn(async () => ({ kind: 'ok', turn: { id: 't1' } })),
  resolveInteraction: vi.fn(async () => ({ kind: 'ok', turn: { id: 't1' } })),
  fetchTurnOperations: vi.fn(async () => ({ kind: 'ok', operations: [] })),
  reconcileOperation: vi.fn(async () => ({ kind: 'ok', operation: {}, turn: { id: 't1' } })),
  streamAgentEvents: vi.fn(),
}));

vi.mock('../../services/story', () => ({
  confirmChapterReviewRevision: vi.fn(),
  fetchChapterReviewRevisionState: vi.fn(async (_projectId: string, reportRunId: string) => ({
    kind: 'ok', state: { report_run_id: reportRunId, revision_run: null, candidate: null },
  })),
  fetchDraftCandidate: vi.fn(),
  fetchLatestNarrativeReviewReport: vi.fn(async () => ({ kind: 'not-found' })),
  stageNarrativeDraftCandidate: vi.fn(),
}));

function seed(events: AgentEventPayload[]) {
  useAgentStore.setState({
    projectId: 'alpha',
    status: 'ready',
    activeSessionId: 's1',
    sessions: [
      {
        id: 's1',
        project_id: 'alpha',
        agent_id: 'a1',
        chapter_id: null,
        title: '续写第八章',
        context: {},
        authorization_mode: 'ask',
        created_at: '2026-09-20T10:00:00+00:00',
        updated_at: '2026-09-20T10:00:00+00:00',
        archived: false,
      },
    ],
    streams: {
      s1: {
        sessionId: 's1',
        status: 'live',
        detail: null,
        projection: emptyProjection(),
      },
    },
  });
  for (const event of events) useAgentStore.getState().ingestEvent('s1', event);
}

it('restores a child task into the timeline without asking the author to approve its wait', () => {
  seed([]);
  const projection = reduceTimeline({
    turns: [{
      id: 't-child', status: 'waiting_user', prompt: '核对灯塔资料',
      pending_interaction: { kind: 'child_wait', items: [{
        kind: 'child_wait', tool_name: 'delegate_readonly_analysis', tool_call_id: 'delegate-1',
      }] },
      child_runs: [{
        child_run_id: 'child-1', status: 'succeeded', profile: 'readonly-analysis',
        instruction: '核对灯塔资料', tools: [], material_refs: [],
        budget_unit: 'model_requests', budget_reserved: 2, budget_used: 1,
        result: { findings: '灯塔资料来源已核对', sources: [], truncated: false },
      }],
    }],
  });
  useAgentStore.setState({ streams: { s1: {
    sessionId: 's1', status: 'live', detail: null, projection,
  } } });
  render(<Timeline projectId="alpha" sessionId="s1" />);
  expect(screen.getByTestId('child-wait-detail').textContent).toContain('等待只读子任务');
  expect(screen.queryByRole('button', { name: '批准' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /只读子任务.*展开/ }));
  expect(screen.getByText('灯塔资料来源已核对')).toBeTruthy();
});

const artifact = (overrides: Partial<AgentArtifactRow> = {}): AgentArtifactRow => ({
  artifact_id: 'a1',
  project_id: 'alpha',
  session_id: 's1',
  turn_id: 't1',
  attempt_id: 'at1',
  kind: 'draft',
  title: '第一章结尾',
  artifact_version: 3,
  target_document_id: 'doc-1',
  target_chapter_id: null,
  base_fingerprint: 'fp_1234567890',
  content_ref: 'sha256:abc',
  content_sha256: 'abc',
  content_chars: 42,
  source_manifest: {},
  status: 'staged',
  incomplete: false,
  applicable: true,
  applied_operation_id: null,
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  ...overrides,
});

function seedArtifacts(rows: AgentArtifactRow[]) {
  useArtifactsStore.setState({ projectId: 'alpha', sessionId: 's1', status: 'ready', rows } as Partial<ArtifactsState>);
}

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  useArtifactsStore.getState().reset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('Timeline', () => {
  it('says there is no turn yet instead of an empty answer', () => {
    seed([]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/这个任务还没有回合/)).toBeTruthy();
  });

  it('loads the chapter review projection into the existing task timeline', async () => {
    vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValueOnce({
      kind: 'ok',
      projection: {
        run: { id: 'run_1', status: 'succeeded', created_at: '2026-10-01T01:00:00Z', error_code: null },
        chapter: { id: 'chapter_1', title: '第一章' },
        source_path: null,
        goal_report: null,
        findings: [],
        report_fingerprint: 'a'.repeat(64),
      },
    });
    seed([]);
    useAgentStore.setState((state) => ({
      sessions: state.sessions.map((session) => ({ ...session, chapter_id: 'chapter_1' })),
    }));

    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(await screen.findByText('本章最近审稿')).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledWith('alpha', 'chapter_1');
  });

  it('shows a provider failure with the server code and a way to retry', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '把结尾改冷一点' } },
      { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'provider_unavailable', message: '模型服务不可用' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByText('失败')).toBeTruthy();
    expect(screen.getByText(/provider_unavailable/)).toBeTruthy();
    expect(screen.getByText('模型服务不可用')).toBeTruthy();
    // The author's own words come back from the queue event, so the transcript reads
    // as an exchange and not as a bare error.
    expect(screen.getByText('把结尾改冷一点')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(retryTurn).toHaveBeenCalledWith('alpha', 's1', 't1');
  });

  it('shows each retry attempt and leaves missing usage and price versions unknown', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', attempt_id: 'at-1', run_id: 'run-1', payload: { prompt: '重试前的用量' } },
      {
        sequence: 2, type: 'run_failed', status: 'failed', turn_id: 't1', attempt_id: 'at-1', run_id: 'run-1',
        payload: { code: 'provider_failed', usage: { requests: 1, tool_calls: 0, input_tokens: 12, output_tokens: null, total_tokens: null, cost: null, price_version: null } },
      },
      {
        sequence: 3, type: 'run_retry', status: 'queued', turn_id: 't1', attempt_id: 'at-2', run_id: 'run-2',
        payload: { attempt_no: 2, retry_of_attempt_id: 'at-1' },
      },
      {
        sequence: 4, type: 'run_failed', status: 'failed', turn_id: 't1', attempt_id: 'at-2', run_id: 'run-2',
        payload: { code: 'provider_failed', usage: { requests: 1, tool_calls: 0, input_tokens: null, output_tokens: null, total_tokens: null, cost: null, price_version: null } },
      },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const disclosure = screen.getByTestId('attempt-usage');
    const groupButton = disclosure.querySelector('button[aria-expanded]') as HTMLButtonElement;
    expect(groupButton.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(groupButton);
    const firstAttempt = screen.getByRole('button', { name: /^第 1 次/ });
    expect(firstAttempt.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(firstAttempt);
    expect(firstAttempt.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: /第 2 次/ }));
    expect(disclosure.textContent).toContain('第 1 次 · 失败');
    expect(disclosure.textContent).toContain('第 2 次 · 失败 · 重试自第 1 次');
    expect(disclosure.textContent).toContain('输入 12 · 输出 未知 · 合计 未知 tokens');
    expect(disclosure.textContent).toContain('费用未知');
  });

  it('lists what an approval will do before offering 批准', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } },
    ]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: {
          ...state.streams.s1,
          projection: {
            ...state.streams.s1.projection,
            turns: {
              ...state.streams.s1.projection.turns,
              t1: {
                ...state.streams.s1.projection.turns.t1,
                waiting: {
                  id: 'int_1',
                  kind: 'approval',
                  expires_at: '2026-09-20T10:05:00+00:00',
                  items: [
                    {
                      interaction_id: 'int_1',
                      tool_call_id: 'call_1',
                      version: 3,
                      kind: 'approval',
                      tool_name: 'write_document',
                      args: { path: '章节/第八章.md', content: '夜色压下来' },
                    },
                  ],
                },
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const detail = screen.getByTestId('interaction-detail');
    expect(screen.getByTestId('approval-item').getAttribute('aria-label')).toBe('待确认：write_document');
    expect(detail.textContent).toContain('write_document');
    expect(detail.textContent).toContain('章节/第八章.md');
    expect(detail.textContent).toContain('1 项');

    fireEvent.click(screen.getByRole('button', { name: '批准' }));
    expect(resolveInteraction).toHaveBeenCalledWith('alpha', {
      sessionId: 's1',
      turnId: 't1',
      decision: 'approve',
      interactionId: 'int_1',
      toolCallId: 'call_1',
      version: 3,
    });
  });

  it('asks for an answer on question interactions instead of showing approval controls', async () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '继续处理' } },
      { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'question' } },
    ]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: {
          ...state.streams.s1,
          projection: {
            ...state.streams.s1.projection,
            turns: {
              ...state.streams.s1.projection.turns,
              t1: {
                ...state.streams.s1.projection.turns.t1,
                waiting: {
                  kind: 'question',
                  items: [{
                    interaction_id: 'int_q1',
                    tool_call_id: 'call_q1',
                    version: 2,
                    kind: 'question',
                    tool_name: 'ask_user_question',
                    args: { question: '按哪个方案继续？', options: ['补全设定', '只写文档'] },
                  }],
                },
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByText('按哪个方案继续？')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '批准' })).toBeNull();
    expect(screen.queryByRole('button', { name: '拒绝' })).toBeNull();
    fireEvent.change(screen.getByLabelText('回答问题'), { target: { value: '补全设定' } });
    fireEvent.click(screen.getByRole('button', { name: '提交回答' }));

    await waitFor(() => expect(resolveInteraction).toHaveBeenCalledWith('alpha', {
      sessionId: 's1',
      turnId: 't1',
      answer: '补全设定',
      interactionId: 'int_q1',
      toolCallId: 'call_q1',
      version: 2,
    }));
    expect(await screen.findByText('已提交回答，Agent 正在继续')).toBeTruthy();
    expect(screen.getByText('你的回答：补全设定')).toBeTruthy();
  });

  it('shows that an approval was accepted before the event stream catches up', async () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } },
    ]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: {
          ...state.streams.s1,
          projection: {
            ...state.streams.s1.projection,
            turns: {
              ...state.streams.s1.projection.turns,
              t1: {
                ...state.streams.s1.projection.turns.t1,
                waiting: {
                  kind: 'approval',
                  items: [{
                    interaction_id: 'int_fast', tool_call_id: 'call_fast', version: 1,
                    kind: 'approval', tool_name: 'stage_fact_change', args: { fact: '新事实' },
                  }],
                },
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByRole('button', { name: '批准' }));

    expect(await screen.findByText('已批准，Agent 正在继续')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '批准' })).toBeNull();
  });

  it('releases the approval controls and reports a thrown request error', async () => {
    vi.mocked(resolveInteraction).mockRejectedValueOnce(new Error('network down'));
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } },
    ]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: {
          ...state.streams.s1,
          projection: {
            ...state.streams.s1.projection,
            turns: {
              ...state.streams.s1.projection.turns,
              t1: {
                ...state.streams.s1.projection.turns.t1,
                waiting: {
                  kind: 'approval',
                  items: [{
                    interaction_id: 'int_throw', tool_call_id: 'call_throw', version: 1,
                    kind: 'approval', tool_name: 'stage_fact_change', args: { fact: '新事实' },
                  }],
                },
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByRole('button', { name: '批准' }));

    expect(await screen.findByText('请求失败：network down')).toBeTruthy();
    expect(screen.getByRole('button', { name: '批准' }).hasAttribute('disabled')).toBe(false);
  });

  it('shows a failed interaction beside the card controls', async () => {
    vi.mocked(resolveInteraction).mockResolvedValueOnce({ kind: 'failed', detail: 'interaction version conflict' });
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } },
    ]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: {
          ...state.streams.s1,
          projection: {
            ...state.streams.s1.projection,
            turns: {
              ...state.streams.s1.projection.turns,
              t1: {
                ...state.streams.s1.projection.turns.t1,
                waiting: {
                  kind: 'approval',
                  items: [{
                    interaction_id: 'int_a1', tool_call_id: 'call_a1', version: 3,
                    kind: 'approval', tool_name: 'write_chapter', args: { chapter_id: 'ch_1' },
                  }],
                },
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByRole('button', { name: '批准' }));

    await waitFor(() => {
      expect(screen.getByTestId('interaction-detail').querySelector('[role="alert"]')?.textContent)
        .toBe('interaction version conflict');
    });
  });

  it('announces a gap in the stream instead of showing a shortened session', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 5, type: 'run_finished', turn_id: 't1', payload: {} },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/第 2–4 条事件缺失/)).toBeTruthy();
  });

  it('an expired approval says so and offers no button that could still approve it', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      {
        sequence: 2,
        type: 'run_waiting',
        turn_id: 't1',
        payload: { items: [{ interaction_id: 'i1', tool_name: 'write_chapter' }], expires_at: '2026-09-20T10:30:00+00:00' },
      },
      { sequence: 3, type: 'run_expired', turn_id: 't1', payload: { code: 'interaction_expired' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByText('确认已过期')).toBeTruthy();
    // 零容忍那一条的形状：作者没答，界面上就不该还有一个能按的批准。
    expect(screen.queryByRole('button', { name: '批准' })).toBeNull();
    expect(screen.queryByRole('button', { name: '拒绝' })).toBeNull();
    expect(screen.queryByText(/等待批准的操作/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(retryTurn).toHaveBeenCalledWith('alpha', 's1', 't1');
  });
});

describe('Timeline 与成果卡片', () => {
  it('将作者输入靠右显示，并省略气泡中的作者标签', () => {
    seed([{ sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '你目前有哪些能力' } }]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const prompt = document.querySelector('[data-turn="t1"] > p');
    expect(prompt?.className).toContain('self-end');
    expect(prompt?.textContent).toBe('你目前有哪些能力');
  });

  it('普通回答只显示在对话里，不再重复显示为回答成果卡', () => {
    seedAnswer('这是给作者看的普通回答。');
    seedArtifacts([artifact({ kind: 'assistant_answer', title: '重复的回答副本' })]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByTestId('answer-body').textContent).toContain('这是给作者看的普通回答。');
    expect(screen.getByTestId('answer-body').textContent).not.toContain('Agent');
    expect(screen.queryByTestId('processed-time')).toBeNull();
    expect(screen.queryByRole('list', { name: '本回合的成果' })).toBeNull();
  });

  it('用服务端记录的真实耗时标注已完成回复', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', created_at: '2026-10-08T12:00:00.000Z', payload: { prompt: '总结这一章' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-08T12:00:01.000Z', payload: {} },
      { sequence: 3, type: 'assistant_message_completed', turn_id: 't1', created_at: '2026-10-08T12:00:03.000Z', payload: { text: '章节总结。' } },
      {
        sequence: 4,
        type: 'run_finished',
        turn_id: 't1',
        created_at: '2026-10-08T12:00:03.340Z',
        status: 'succeeded',
        payload: { usage: { duration_ms: 2340 } },
      },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByTestId('processed-time').textContent).toBe('已处理时间 2.3 秒');
    expect(screen.getByTestId('answer-body').textContent).toContain('章节总结。');
    expect(screen.getByTestId('answer-body').textContent).not.toContain('Agent');
  });

  it('旧记录缺少耗时字段时，根据真实开始和结束时间计算', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', created_at: '2026-10-08T12:00:01.000Z', payload: {} },
      { sequence: 2, type: 'assistant_message_completed', turn_id: 't1', created_at: '2026-10-08T12:00:03.000Z', payload: { text: '章节总结。' } },
      { sequence: 3, type: 'run_finished', turn_id: 't1', created_at: '2026-10-08T12:00:03.340Z', status: 'succeeded', payload: {} },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByTestId('processed-time').textContent).toBe('已处理时间 2.3 秒');
  });

  it('运行中的回合把真实工具步骤显示在即时活动区，并保留取消操作', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查稿件' } },
      {
        sequence: 2,
        type: 'tool_requested',
        turn_id: 't1',
        payload: { tool_name: 'read_file', tool_call_id: 'private-call-id', args: { path: 'private-draft.md' } },
      },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    const activity = screen.getByTestId('agent-activity');
    const loader = screen.getByTestId('agent-thinking-loader');
    expect(loader.getAttribute('aria-hidden')).toBe('true');
    expect(loader.children).toHaveLength(9);
    expect(loader.className).toContain('grid-cols-[repeat(3,4px)]');
    expect(loader.className).toContain('gap-[1.5px]');
    expect((loader.children[0] as HTMLElement).style.animation).toContain('agent-pixel-on');
    expect((loader.children[4] as HTMLElement).style.animation).toBe('none');
    expect(activity.querySelector('[role="status"]')?.getAttribute('aria-live')).toBe('polite');
    expect(screen.getByText('正在执行')).toBeTruthy();
    expect(activity.textContent).toContain('正在执行 read_file');
    expect(activity.textContent).toContain('执行中');
    expect(activity.textContent).not.toContain('private-call-id');
    expect(activity.textContent).not.toContain('private-draft.md');
    expect(screen.queryByRole('timer')).toBeNull();
    expect(screen.getByRole('button', { name: '取消' })).toBeTruthy();
  });

  it('shows a shimmer label and elapsed time from the actual run_started event', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-08T12:00:05.000Z'));
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', created_at: '2026-10-08T11:59:00.000Z', payload: { prompt: '检查稿件' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-08T12:00:02.000Z', payload: {} },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    const label = screen.getByRole('status').querySelector('[data-testid="agent-activity-label"]');
    expect(label?.classList.contains('agent-activity-shimmer')).toBe(true);
    const timer = screen.getByRole('timer');
    expect(timer.textContent).toBe('已运行 3 秒');
    act(() => vi.advanceTimersByTime(1_000));
    expect(timer.textContent).toBe('已运行 4 秒');
  });

  it('执行记录按工具调用展开真实状态变化，不泄露参数、结果与调用 ID', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查稿件' } },
      {
        sequence: 2,
        type: 'tool_requested',
        turn_id: 't1',
        payload: { tool_name: 'read_file', tool_call_id: 'private-call-id', args: { path: 'private-draft.md' } },
      },
      {
        sequence: 3,
        type: 'tool_finished',
        turn_id: 't1',
        status: 'succeeded',
        payload: { tool_name: 'read_file', tool_call_id: 'private-call-id', outcome: 'success', result: 'private result' },
      },
      { sequence: 4, type: 'run_finished', turn_id: 't1', status: 'succeeded', payload: {} },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const log = screen.getByTestId('execution-log');
    const groupButton = log.querySelector('button[aria-expanded]') as HTMLButtonElement;
    expect(groupButton.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(groupButton);
    expect(groupButton.getAttribute('aria-expanded')).toBe('true');
    const callButton = screen.getByRole('button', { name: /read_file.*已完成/ });
    expect(callButton.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(callButton);
    expect(callButton.getAttribute('aria-expanded')).toBe('true');
    expect(log.textContent).toContain('read_file');
    expect(log.textContent).toContain('已完成');
    expect(log.textContent).toContain('工具调用已请求');
    expect(log.textContent).toContain('工具调用已完成');
    expect(log.textContent).not.toContain('private-call-id');
    expect(log.textContent).not.toContain('private-draft.md');
    expect(log.textContent).not.toContain('private result');
  });

  it('把成果挂在产生它的那一回合下面', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_finished', turn_id: 't1', payload: {} },
    ]);
    seedArtifacts([artifact(), artifact({ artifact_id: 'a2', turn_id: 'other' })]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const row = screen.getByText('第一章结尾').closest('li');
    expect(row?.parentElement?.parentElement?.getAttribute('data-turn')).toBe('t1');
    expect(row?.getAttribute('data-artifact')).toBe('a1');
    expect(row?.textContent).toContain('第 3 版');
    expect(row?.textContent).toContain('doc-1');
    // T15 只交付可审阅的对象：没有「应用」这条路可点。
    expect(screen.queryByRole('button', { name: /应用/ })).toBeNull();
    expect(screen.queryByText('未绑定目标，只能阅读')).toBeNull();
  });

  it('未完成的流式内容明确写着不能应用', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'usage_limit_exceeded' } },
    ]);
    seedArtifacts([artifact({ incomplete: true, applicable: false })]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/未完成的流式内容/)).toBeTruthy();
  });

  it('没有目标的成果只说能读，不假装能落地', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_finished', turn_id: 't1', payload: {} },
    ]);
    seedArtifacts([artifact({ target_document_id: null })]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/未绑定目标，只能阅读/)).toBeTruthy();
  });
});

/** 一个写文件类工具的审批项：服务端 `public_pending` 本来就把这些键发给前端了。 */
function seedApproval(item: Record<string, unknown>, waitingExtras: Record<string, unknown> = {}) {
  seed([
    { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
    { sequence: 2, type: 'run_waiting', turn_id: 't1', payload: { kind: 'approval' } },
  ]);
  useAgentStore.setState((state) => ({
    streams: {
      ...state.streams,
      s1: {
        ...state.streams.s1,
        projection: {
          ...state.streams.s1.projection,
          turns: {
            ...state.streams.s1.projection.turns,
            t1: {
              ...state.streams.s1.projection.turns.t1,
              waiting: { id: 'int_1', kind: 'approval', items: [item], ...waitingExtras },
            },
          },
        },
      },
    },
  }));
}

describe('审批详情（F04 / U11）', () => {
  it('说出这一笔要改哪个目标、绑的是哪个版本', () => {
    seedApproval({
      interaction_id: 'int_1',
      tool_name: 'write_chapter',
      args: { path: '章节/第八章.md', expected_hash: 'a1b2c3d4e5f6a7b8' },
      version: 3,
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const detail = screen.getByTestId('interaction-detail');
    expect(detail.textContent).toContain('目标');
    expect(detail.textContent).toContain('章节/第八章.md');
    expect(detail.textContent).toContain('版本');
    // 绑的是哪一版必须看得见 —— 批准要绑定实际执行参数与目标版本（RTK §6）。
    expect(detail.textContent).toContain('a1b2c3d4e5f6a7b8');
    expect(detail.textContent).toContain('3');
  });

  it('长预览默认收起，展开后完整可读而不是被截成一行', () => {
    const long = '门外的风把沙粒推到了门槛。'.repeat(120);
    seedApproval({
      interaction_id: 'int_1',
      tool_name: 'write_chapter',
      args: { path: '章节/第八章.md' },
      preview: long,
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const detail = screen.getByTestId('interaction-detail');
    const toggle = screen.getByRole('button', { name: /展开完整预览/ });
    // 收起的时候那一整段不该在页面上（批准按钮会被顶出视野）。
    expect(screen.queryByTestId('approval-preview')).toBeNull();
    expect(detail.textContent).not.toContain(long.slice(-12));
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    expect(screen.getByTestId('approval-preview')).toBeTruthy();
    expect(detail.textContent).toContain(long.slice(-12));
  });

  it('到期时间说人话，原始 ISO 仍可取用', () => {
    const future = new Date(Date.now() + 5 * 60_000).toISOString();
    seedApproval(
      {
        interaction_id: 'int_1',
        tool_name: 'write_chapter',
        args: { path: '章节/第八章.md' },
      },
      // 到期时间挂在 waiting 那一层（`public_pending` 就是这么发的），不是 item 上。
      { expires_at: future },
    );
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const detail = screen.getByTestId('interaction-detail');
    // 看得见的那一句是人话；原始 ISO 仍在 DOM 里可取用，但它不占作者要读的那一行。
    const human = screen.getByTestId('interaction-expires').textContent ?? '';
    expect(human).not.toContain(future);
    expect(human).toMatch(/分钟后过期|秒后过期|小时后过期/);
    expect(screen.getByTestId('interaction-expires-raw').textContent).toContain(future);
    expect(detail).toBeTruthy();
  });
});

describe('写文件那一笔的正文也要能读全（F04 第 3 片，真后端量出来的缺口）', () => {
  // `frontend/scripts/f04-unknown-proof.mjs` 的 card 那一档量到：write_file 的审批卡上
  // 服务端 `preview` 只有 15 字（一句摘要），真正要批准的正文整段在 `args.content` 里，
  // 旧实现把它拼进一个 `truncate` 的行 —— 作者批准的是一个自己读不到的东西。
  const BODY = '审批卡要说出这一笔的目标与版本。\n'.repeat(30);

  function seedWriteApproval() {
    seedApproval({
      interaction_id: 'int_write',
      kind: 'approval',
      tool_name: 'write_file',
      version: 1,
      args: { path: 'notes/f04-approval-card.md', content: BODY, mode: 'replace' },
      preview: '将替换 1 个文件',
    });
  }

  it('正文默认收着一行，但给出展开的出口', () => {
    seedWriteApproval();
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const item = screen.getByTestId('approval-item');
    expect(item.textContent).not.toContain(BODY);
    expect(screen.getByRole('button', { name: /展开完整正文/ })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /展开完整正文/ }));
    expect(screen.getByTestId('approval-arg-content').textContent).toContain(BODY);
    // 展开之后批准/拒绝不能被顶走：收起的出口要在同一格里。
    expect(screen.getByRole('button', { name: /收起完整正文/ })).toBeTruthy();
  });

  it('短参数不需要展开这一层（别给一切内容都加一刀）', () => {
    seedApproval({
      interaction_id: 'int_short',
      kind: 'approval',
      tool_name: 'write_file',
      version: 1,
      args: { path: 'notes/a.md', mode: 'append' },
      preview: '追加一小段',
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.queryByRole('button', { name: /展开完整正文/ })).toBeNull();
    expect(screen.getByTestId('approval-item').textContent).toContain('append');
  });
});

describe('unknown 不冒充普通重试（F04 / U11）', () => {
  it('结果未确认时不给「重试」，并说明为什么', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '把这一章收掉' } },
      { sequence: 2, type: 'run_unknown', turn_id: 't1', payload: { code: 'service_restarted' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/结果未确认/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
    // 「重试」对 unknown 意味着可能造成第二次写入，所以这里一句解释都不能省。
    expect(screen.getByRole('status').textContent).toContain('第二次');
    expect(screen.getByRole('button', { name: /复制诊断信息/ })).toBeTruthy();
  });

  it('真失败仍然给「重试」（对照，防修过头）', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'provider_unavailable', message: '模型服务不可用' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy();
  });
});

const operation = (overrides: Partial<AgentOperationRow> = {}): AgentOperationRow => ({
  operation_id: 'op1',
  turn_id: 't1',
  tool_name: 'write_chapter',
  status: 'outcome_unknown',
  preview: { target: 'notes/ch08.md', summary: '替换第八章结尾' },
  ...overrides,
});

function seedUnknownTurn() {
  seed([
    { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '把这一章收掉' } },
    { sequence: 2, type: 'run_unknown', turn_id: 't1', payload: { code: 'service_restarted' } },
  ]);
}

it('unsafe legacy retry refusal loads and displays the recorded applied result', async () => {
  vi.mocked(retryTurn).mockResolvedValueOnce({
    kind: 'failed',
    detail: 'retry_requires_reconciliation: review the applied result before continuing',
  });
  vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
    kind: 'ok',
    operations: [operation({
      status: 'applied',
      preview: { target: 'story://characters/gu-ning', summary: '创建顾宁的人物资料' },
      result: { entity_id: 'entity_gu_ning', name: '顾宁', summary: '已经落地的人物设定' },
    })],
  });
  seed([
    { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '创建顾宁' } },
    { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'provider_unavailable', message: '模型服务不可用' } },
  ]);
  render(<Timeline projectId="alpha" sessionId="s1" />);

  fireEvent.click(screen.getByRole('button', { name: '重试' }));

  const review = await screen.findByTestId('applied-operation-review');
  await waitFor(() => expect(fetchTurnOperations).toHaveBeenCalledWith('alpha', 's1', 't1'));
  expect(review.textContent).toContain('story://characters/gu-ning');
  expect(review.textContent).toContain('已经落地的人物设定');
  expect(fetchTurnOperations).toHaveBeenCalledWith('alpha', 's1', 't1');
  expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
});

describe('unknown 的出口是服务端对账（F04 第 2 片 / U11）', () => {
  it('落盘记录要点开才读，界面自己不会碰任何写入', async () => {
    seedUnknownTurn();
    render(<Timeline projectId="alpha" sessionId="s1" />);
    // 「不自动重发可能有副作用的动作」在这里是可测量的：挂载阶段连读请求都不该发出去，
    // 更不用说 reconcile —— 那一笔会改账本。
    expect(fetchTurnOperations).not.toHaveBeenCalled();
    expect(reconcileOperation).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    await waitFor(() => expect(fetchTurnOperations).toHaveBeenCalledWith('alpha', 's1', 't1'));
    expect(reconcileOperation).not.toHaveBeenCalled();
  });

  it('列出每一笔要动什么、动到哪里、现在算什么状态', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [operation(), operation({ operation_id: 'op2', tool_name: 'read_file', status: 'applied', preview: { target: 'notes/ch07.md' } })],
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    expect(await screen.findByText('write_chapter')).toBeTruthy();
    expect(screen.getByText('notes/ch08.md')).toBeTruthy();
    expect(screen.getByText('替换第八章结尾')).toBeTruthy();
    expect(screen.getByText('read_file')).toBeTruthy();
    expect(screen.getAllByText(/结果未知|已落地|未落地/).length).toBeGreaterThan(0);
  });

  it('只有结果未知的那一笔写入操作给判定按钮，已落地的只读操作不给', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [
        operation(),
        operation({ operation_id: 'op2', tool_name: 'read_file', status: 'applied' }),
        operation({ operation_id: 'op3', tool_name: 'write_file', status: 'failed' }),
      ],
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    await screen.findByText('read_file');

    expect(screen.getAllByRole('button', { name: '已经落地' })).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: '没有落地' })).toHaveLength(1);
  });

  it('这一笔没有可对账的记录时，说清楚而没有按钮可点', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({ kind: 'ok', operations: [] });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    const empty = await screen.findByTestId('operation-list');
    expect(empty.textContent).toContain('没有登记任何落盘操作');
    expect(screen.queryByRole('button', { name: '已经落地' })).toBeNull();
  });

  it('读记录失败时说失败，不空成「没有记录」', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({ kind: 'failed', detail: 'boom' });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    const failed = await screen.findByTestId('operation-read-failed');
    expect(failed.textContent).toContain('读取落盘记录失败');
    expect(failed.textContent).not.toContain('没有登记任何落盘操作');
  });

  it('判定送的是作者选的那一个，服务端证不上就照原话拒绝', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({ kind: 'ok', operations: [operation()] });
    vi.mocked(reconcileOperation).mockResolvedValueOnce({
      kind: 'refused',
      detail: 'current target hash does not prove the requested reconcile decision',
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    fireEvent.click(await screen.findByRole('button', { name: '没有落地' }));

    await waitFor(() =>
      expect(reconcileOperation).toHaveBeenCalledWith('alpha', {
        sessionId: 's1',
        turnId: 't1',
        operationId: 'op1',
        decision: 'not_applied',
      }),
    );
    const refusal = await screen.findByTestId('reconcile-result');
    expect(refusal.textContent).toContain('未对账');
    expect(refusal.textContent).toContain('current target hash');
    // 拒绝之后仍然可以继续判另一种，而不是把这一笔锁死。
    expect(screen.getByRole('button', { name: '已经落地' })).toBeTruthy();
  });

  it('连点两次只送一个判定', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({ kind: 'ok', operations: [operation()] });
    let release: (value: ReconcileResult) => void = () => {};
    vi.mocked(reconcileOperation).mockImplementationOnce(
      () => new Promise<ReconcileResult>((resolve) => { release = resolve; }),
    );
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    fireEvent.click(await screen.findByRole('button', { name: '已经落地' }));
    // 判定是会改账本的那一类：第一笔还没回来之前，第二次点击不能把它变成两笔。
    const again = screen.getByRole('button', { name: '已经落地' });
    expect(again.hasAttribute('disabled')).toBe(true);
    fireEvent.click(again);
    expect(reconcileOperation).toHaveBeenCalledTimes(1);
    release({ kind: 'refused', detail: 'x' });
  });

  it('对账成功后回合仍然写着结果未确认，只有那一笔变了', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({ kind: 'ok', operations: [operation()] });
    vi.mocked(reconcileOperation).mockResolvedValueOnce({
      kind: 'ok',
      operation: operation({ status: 'reconciled' }),
      turn: { id: 't1', session_id: 's1', status: 'unknown' },
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    fireEvent.click(await screen.findByRole('button', { name: '已经落地' }));

    const result = await screen.findByTestId('reconcile-result');
    expect(result.textContent).toContain('已对账为已经落地');
    // RTK §4：operation 被判定落地不等于这一回合成功了——回合仍由服务端事件说话。
    expect(screen.getByText(/结果未确认/)).toBeTruthy();
    expect(screen.queryByText('已完成')).toBeNull();
  });
});

/** 走到 projection 的真事件形状：`text_delta` 是线上一致的键（`event_projection.py`）。 */
function seedAnswer(text: string) {
  seed([
    { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '给这一段排版。' } },
    { sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: text } },
    { sequence: 3, type: 'run_succeeded', turn_id: 't1', payload: {} },
  ]);
}

describe('回复的安全排版与技术诊断收起（F04 第 3 片）', () => {
  it('正常连接状态不占据可视页眉，但保留辅助技术状态信号', () => {
    seed([]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const status = screen.getByTestId('stream-status');
    expect(status.textContent).toBe('已连接');
    expect(status.className).toContain('sr-only');
  });

  it('事件流状态：常规说已连接，异常说清是哪一种', () => {
    // U08 曾把「已连接」删掉过，随后撤回：`browser-tests/` 有 7 支 spec、16 处断言
    // 拿它当事件流就绪的同步点。这条用例现在把**两件事**都钉住：
    // 常规态有词，异常态说的是具体哪一种失败，而且都不共用同一个词。
    expect(streamLabel('live', 'idle')).toBe('已连接');
    expect(streamLabel('live', 'running')).toBe('正在接收事件');
    expect(streamLabel('failed', 'idle')).toBe('事件流读取失败');
    expect(streamLabel('retry', 'idle')).toBe('事件流中断，正在续传');
    expect(streamLabel('connecting', 'idle')).toBe('连接中');
    expect(streamLabel('unauthorized', 'idle')).toBe('需要登录');
  });

  it('正文按 Markdown 排：标题与粗体成了真元素，字号是可读档', () => {
    seedAnswer('## 结尾处理\n\n她把稿子**推回去**重写了一遍。');
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    expect(body.querySelector('h2')?.textContent).toBe('结尾处理');
    expect(body.querySelector('strong')?.textContent).toBe('推回去');
    // 字号真正的实测在浏览器门（answer-typography.spec.ts 量到 15px、每行 34–45 字）。
    // 这里只钉住"用的是正文档 token"，别退回界面档（text-ui = 13px）。
    expect(body.className).toMatch(/(^|\s)text-body(\s|$)/);
    // 行内码是 `[&_code]:text-ui`，所以只能匹配裸类名，不能整串包含判断。
    expect(body.className).not.toMatch(/(^|\s)text-ui(\s|$)/);
  });

  it('危险载荷进不来：onerror、script、javascript: 一个都不留', () => {
    seedAnswer(
      '<img src=x onerror="alert(1)"> <script>alert(2)<\/script> [点我](javascript:alert(3)) [外链](https://example.com/a.png)',
    );
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    expect(body.querySelector('script')).toBeNull();
    expect(body.innerHTML).not.toContain('onerror');
    const links = [...body.querySelectorAll('a')];
    expect(links.some((a) => (a.getAttribute('href') ?? '').startsWith('javascript:'))).toBe(false);
    // 白名单内的 http(s) 仍然能走：安全排版不等于把链接全杀了。
    expect(links.some((a) => a.getAttribute('href') === 'https://example.com/a.png')).toBe(true);
  });

  it('排版失败时退回纯文本，作者的字一个字都不丢', async () => {
    const preview = await import('../../domain/preview');
    const spy = vi.spyOn(preview, 'renderPreview').mockImplementation(() => {
      throw new Error('marked 坏了');
    });
    seedAnswer('这一句必须原样出现在屏幕上。');
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    expect(body.textContent).toContain('这一句必须原样出现在屏幕上。');
    expect(body.textContent).not.toContain('Agent');
    // 退回的是文本节点，不是把 HTML 源码当字面量显示出来。
    expect(body.textContent).not.toContain('<p>');
    spy.mockRestore();
  });

  it('游标等技术读数默认收起，但仍在 DOM 里（perf-budget 靠它数重放）', () => {
    seedAnswer('正文。');
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const header = screen.getByTestId('stream-header');
    // 页眉只留「连接状态 + 缺失告警」这类作者要即时知道的，技术读数收起来。
    expect(header.contains(screen.getByTestId('stream-status'))).toBe(true);
    expect(screen.getByTestId('stream-status').textContent).toBeTruthy();
    expect(header.textContent).not.toContain('游标 #');
    const carried = screen.getByTestId('stream-cursor');
    expect(carried.textContent).toBe('游标 #3');
    expect(carried.hasAttribute('aria-hidden')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: /技术诊断/ }));
    const panel = screen.getByTestId('stream-diagnostics');
    expect(panel.textContent).toContain('游标 #3');
    expect(panel.textContent).toContain('3 条事件');
  });
});
