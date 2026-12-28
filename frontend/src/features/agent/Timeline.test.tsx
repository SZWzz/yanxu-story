import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { Timeline, streamLabel } from './Timeline';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore, type ArtifactsState } from '../../state/artifacts';
import type { AgentArtifactRow, AgentOperationRow, ReconcileResult } from '../../services/agent';
import { fetchTurnOperations, reconcileOperation, resolveInteraction, retryTurn } from '../../services/agent';
import { emptyProjection, reduceTimeline, type AgentEventPayload } from '../../domain/agentStream';
import { fetchLatestNarrativeReviewReport } from '../../services/story';
import * as turnTranscript from '../../domain/turnTranscript';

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

describe('按顺序分段展示 Agent 输出', () => {
  it('前面已有回答时，新思考仍保持运行并完整显示单次批量增量', () => {
    vi.useFakeTimers();
    const reasoning = '继续核对资料。'.repeat(100) + '这段结束。';
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1' },
      { sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '先查看资料。' } },
      { sequence: 3, type: 'tool_requested', turn_id: 't1', payload: { tool_name: 'read_file', tool_call_id: 'r1' } },
      { sequence: 4, type: 'tool_finished', turn_id: 't1', payload: { tool_name: 'read_file', tool_call_id: 'r1' }, status: 'succeeded' },
      { sequence: 5, type: 'context_dispatched', turn_id: 't1' },
      { sequence: 6, type: 'assistant_thinking_delta', turn_id: 't1', payload: { thinking_delta: reasoning } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const log = screen.getByTestId('execution-log');
    act(() => vi.advanceTimersByTime(800));
    expect(log.querySelector('button')?.getAttribute('aria-expanded')).toBe('true');
    expect(log.querySelector('button [role="status"]')?.textContent).toBe('思考');
    expect(log.querySelector('[aria-label="模型思考过程"]')?.textContent).toBe(reasoning);
  });

  it('运行状态保持最上方，后续思考接在回答和工具之后并独立折叠', () => {
    vi.useFakeTimers();
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '检查并补全关系' } },
      { sequence: 2, type: 'context_dispatched', turn_id: 't1' },
      { sequence: 3, type: 'assistant_thinking_delta', turn_id: 't1', payload: { thinking_delta: '先确认资料范围。' } },
      { sequence: 4, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '我先读取关系资料。' } },
      { sequence: 5, type: 'tool_requested', turn_id: 't1', payload: { tool_name: 'read_chapter', tool_call_id: 'read-1' } },
      { sequence: 6, type: 'tool_finished', turn_id: 't1', status: 'succeeded', payload: { tool_name: 'read_chapter', tool_call_id: 'read-1' } },
      { sequence: 7, type: 'context_dispatched', turn_id: 't1' },
      { sequence: 8, type: 'assistant_thinking_delta', turn_id: 't1', payload: { thinking_delta: '现在核对两人的关系。' } },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);
    const row = container.querySelector('[data-turn="t1"]')!;
    const logs = screen.getAllByTestId('execution-log');
    expect(logs).toHaveLength(2);
    const answer = screen.getByText('我先读取关系资料。');
    const tools = screen.getByTestId('tool-call-chips');
    const activity = screen.getByTestId('agent-activity');
    const before = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(before(activity, logs[0])).toBe(true);
    expect(before(logs[0], answer)).toBe(true);
    expect(before(answer, tools)).toBe(true);
    expect(before(tools, logs[1])).toBe(true);
    act(() => vi.advanceTimersByTime(800));
    expect(logs[0].querySelector('button')?.getAttribute('aria-expanded')).toBe('false');
    expect(logs[1].querySelector('button')?.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(logs[0].querySelector('button')!);
    expect(logs[0].querySelector('button')?.getAttribute('aria-expanded')).toBe('true');
    expect(logs[1].querySelector('button')?.getAttribute('aria-expanded')).toBe('true');
    act(() => {
      useAgentStore.getState().ingestEvent('s1', { sequence: 9, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '关系已核对。' } });
      useAgentStore.getState().ingestEvent('s1', { sequence: 10, type: 'assistant_message_completed', turn_id: 't1', payload: { text: '我先读取关系资料。关系已核对。' } });
      useAgentStore.getState().ingestEvent('s1', { sequence: 11, type: 'run_finished', turn_id: 't1', status: 'succeeded' });
    });
    expect(screen.getAllByText('我先读取关系资料。')).toHaveLength(1);
    expect(screen.getAllByText('关系已核对。')).toHaveLength(1);
    expect(row.querySelectorAll('[data-transcript-kind="answer"]')).toHaveLength(2);
    expect(screen.queryByTestId('agent-activity')).toBeNull();
    expect(logs[1].querySelector('button')?.getAttribute('aria-expanded')).toBe('false');
  });
});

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

function seedQuestion() {
  seed([
    { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '继续处理' } },
    {
      sequence: 2,
      type: 'user_question_required',
      turn_id: 't1',
      status: 'waiting_user',
      payload: {
        calls: [{
          tool_name: 'ask_user_question',
          tool_call_id: 'call_q1',
          args: { question: '请确认关系方向与城市设定', options: ['白守拙是顾宁的师父', '两座城市都保留'] },
        }],
      },
    },
    { sequence: 3, type: 'run_waiting', turn_id: 't1', payload: { kind: 'question' } },
  ]);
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
  it('shows the sent user bubble while context is preparing without a status row', () => {
    seed([]);
    act(() => {
      useAgentStore.getState().beginOptimisticMessage('s1', '刚发出的需求', Date.now());
    });

    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByTestId('pending-message').textContent).toBe('刚发出的需求');
    expect(screen.queryByTestId('agent-activity')).toBeNull();
    expect(screen.queryByText('正在运行')).toBeNull();
    expect(screen.queryByText('正在核对请求')).toBeNull();
  });

  it('says there is no turn yet instead of an empty answer', () => {
    seed([]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/这个任务还没有开始/)).toBeTruthy();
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

  it('模型未配置给出可换行的恢复说明，技术码只放在诊断里', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '续写' } },
      { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'provider_unavailable', message: '没有配置可用的 Agent 模型服务（诊断：provider=offline）' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
    const message = screen.getByText('模型服务暂不可用，请检查模型连接后重试。');
    expect(message.className).not.toContain('truncate');
    const diagnostic = screen.getByText(/provider_unavailable/).closest('details');
    expect(diagnostic).not.toBeNull();
    expect(diagnostic?.open).toBe(false);
    expect(screen.getByRole('button', { name: '配置模型' })).toBeTruthy();
  });

  it('状态冲突与非 provider 的 agent_failed 不误报为模型服务暂不可用', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '继续改第五章' } },
      {
        sequence: 2,
        type: 'run_failed',
        turn_id: 't1',
        payload: {
          code: 'agent_state_conflict',
          message: '任务恢复或执行时发现记录冲突：checkpoint 的指令指纹为空或已变化，不能按旧快照恢复',
          retryable: false,
        },
      },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);

    expect(screen.getByText('任务恢复或执行时发现记录冲突：checkpoint 的指令指纹为空或已变化，不能按旧快照恢复')).toBeTruthy();
    expect(screen.queryByText('模型服务暂不可用，请检查模型连接后重试。')).toBeNull();
    expect(screen.queryByRole('button', { name: '配置模型' })).toBeNull();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
  });

  it('非 provider 错误即使带诊断字段也不改写成模型连接故障', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '继续改第五章' } },
      {
        sequence: 2,
        type: 'run_failed',
        turn_id: 't1',
        payload: {
          code: 'agent_failed',
          message: 'Agent 运行失败，未生成可确认的回答。（诊断：provider=command-code；model=deepseek/deepseek-v4.1-flash；HTTP 409）',
        },
      },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);

    expect(screen.queryByText('模型服务暂不可用，请检查模型连接后重试。')).toBeNull();
    expect(screen.getAllByText(/Agent 运行失败，未生成可确认的回答。/).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole('button', { name: '配置模型' })).toBeNull();
  });

  it('不再把尝试用量作为单独的折叠行显示', () => {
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

    expect(screen.queryByTestId('attempt-usage')).toBeNull();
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
                  expires_at: new Date(Date.now() + 300_000).toISOString(),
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
    expect(screen.getByTestId('approval-item').getAttribute('aria-label')).toBe('待确认：写入文稿');
    expect(detail.textContent).toContain('write_document');
    expect(detail.textContent).toContain('章节/第八章.md');
    expect(detail.textContent).toContain('1 / 1');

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
    fireEvent.change(screen.getByLabelText('也可以补充说明'), { target: { value: '补全设定' } });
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

  it('submits multiple choices and a separate note as one author answer', async () => {
    seedQuestion();
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: '改为多选' }));
    fireEvent.click(screen.getByRole('button', { name: '两座城市都保留' }));
    fireEvent.click(screen.getByRole('button', { name: '白守拙是顾宁的师父' }));
    fireEvent.change(screen.getByLabelText('补充说明（可选）'), { target: { value: '  先暂存，不采用。  ' } });
    fireEvent.click(screen.getByRole('button', { name: '提交回答' }));
    const answer = '白守拙是顾宁的师父\n两座城市都保留\n\n补充：先暂存，不采用。';
    await waitFor(() => expect(resolveInteraction).toHaveBeenCalledWith('alpha', {
      sessionId: 's1', turnId: 't1', answer,
      toolCallId: 'call_q1',
    }));
    expect(await screen.findByText('已提交回答，Agent 正在继续')).toBeTruthy();
    expect(screen.getByText(/^你的回答：/).textContent).toBe(`你的回答：${answer}`);
  });

  it('renders the author question directly from its durable event', () => {
    seedQuestion();
    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.getByRole('region', { name: '等待作者回答' })).toBeTruthy();
    expect(screen.getByText('请确认关系方向与城市设定')).toBeTruthy();
    expect(screen.getByRole('button', { name: '提交回答' })).toBeTruthy();
  });

  it('keeps the submit footer visible while question details scroll inside the card', () => {
    seedQuestion();
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const card = screen.getByTestId('interaction-detail');
    const body = screen.getByTestId('approval-item-body');
    const footer = screen.getByTestId('approval-submit-footer');

    expect(card.className).toContain('max-h-[min(42vh,28rem)]');
    expect(body.className).toContain('min-h-0');
    expect(body.className).toContain('overflow-y-auto');
    expect(body.nextElementSibling).toBe(footer);
    expect(footer.className).toContain('shrink-0');
  });

  it('keeps the optional answer inside the choice menu and labels the approval step', () => {
    seedQuestion();
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const choiceMenu = screen.getByRole('group', { name: '选择回答' });
    const optionalAnswer = screen.getByLabelText('也可以补充说明');
    expect(choiceMenu.contains(optionalAnswer)).toBe(true);
    const highlight = choiceMenu.firstElementChild as HTMLElement;
    const firstOption = screen.getByRole('button', { name: '白守拙是顾宁的师父' });
    vi.spyOn(choiceMenu, 'getBoundingClientRect').mockReturnValue({ top: 100 } as DOMRect);
    vi.spyOn(firstOption, 'getBoundingClientRect').mockReturnValue({ top: 132, height: 32 } as DOMRect);
    fireEvent.mouseOver(firstOption);
    expect(highlight.style.top).toBe('32px');
    expect(highlight.style.opacity).toBe('1');
    expect(screen.getByTestId('approval-step-counter').getAttribute('aria-label'))
      .toBe('第 1 项，共 1 项');
  });

  it('keeps a single choice when switching modes and disables an empty multi answer', () => {
    seedQuestion();
    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: '两座城市都保留' }));
    fireEvent.click(screen.getByRole('button', { name: '改为多选' }));
    const city = screen.getByRole('button', { name: '两座城市都保留' });
    expect(city.getAttribute('aria-pressed')).toBe('true');
    expect((screen.getByLabelText('补充说明（可选）') as HTMLTextAreaElement).value).toBe('');
    fireEvent.click(city);
    expect((screen.getByRole('button', { name: '提交回答' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(city);
    fireEvent.click(screen.getByRole('button', { name: '白守拙是顾宁的师父' }));
    fireEvent.change(screen.getByLabelText('补充说明（可选）'), { target: { value: '先暂存。' } });
    fireEvent.click(screen.getByRole('button', { name: '改为单选' }));
    expect((screen.getByLabelText('也可以补充说明') as HTMLTextAreaElement).value)
      .toBe('白守拙是顾宁的师父\n两座城市都保留\n\n补充：先暂存。');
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

  it('运行中的回合显示真实活动与独立工具状态，不泄漏私有调用 ID', () => {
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
    expect(activity.textContent).toContain('正在运行');
    const tools = screen.getByTestId('tool-call-chips');
    fireEvent.click(within(tools).getByRole('button', { name: /工具调用/ }));
    fireEvent.click(within(tools).getByRole('button', { name: /读取.*private-draft/ }));
    expect(tools.textContent).toContain('工具调用已请求');
    expect(activity.textContent).not.toContain('private-call-id');
    expect(activity.textContent).not.toContain('private-draft.md');
    expect(screen.queryByRole('timer')).toBeNull();
    // 中止入口由 Composer 持有，另有实际取消请求测试；Timeline 保留权威运行状态。
    expect(useAgentStore.getState().streams.s1.projection.turns.t1.outcome).toBe('running');
  });

  it('shows a shimmer label and elapsed time from the actual run_started event', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-08T12:00:05.000Z'));
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', created_at: '2026-10-08T11:59:00.000Z', payload: { prompt: '检查稿件' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-08T12:00:02.000Z', payload: {} },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    const label = screen.getByTestId('agent-activity-label');
    expect(label?.classList.contains('agent-activity-shimmer')).toBe(true);
    const timer = screen.getByRole('timer');
    expect(timer.textContent).toBe('已运行 3 秒');
    act(() => vi.advanceTimersByTime(1_000));
    expect(timer.textContent).toBe('已运行 4 秒');
  });

  it('执行记录展开真实工具状态，Coding 显示文件路径但隐藏调用 ID 与结果', () => {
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

    const log = screen.getByTestId('tool-call-chips');
    const groupButton = within(log).getByRole('button', { name: /工具调用/ });
    expect(groupButton.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(groupButton);
    expect(groupButton.getAttribute('aria-expanded')).toBe('true');
    const callButton = within(log).getByRole('button', { name: /读取.*private-draft/ });
    expect(callButton.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(callButton);
    expect(callButton.getAttribute('aria-expanded')).toBe('true');
    expect(log.textContent).toContain('读取');
    expect(log.textContent).toContain('已完成');
    expect(log.textContent).toContain('工具调用已请求');
    expect(log.textContent).toContain('工具调用已完成');
    expect(log.textContent).not.toContain('private-call-id');
    expect(log.textContent).toContain('private-draft.md');
    expect(log.textContent).not.toContain('private result');
  });

  it('完成回合即使只收到思考活动标记，也显示思考耗时且不渲染空白详情', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查工具路由' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-11T01:00:00.000Z', payload: {} },
      { sequence: 3, type: 'assistant_thinking_delta', turn_id: 't1', payload: { activity: 'thinking' } },
      { sequence: 4, type: 'assistant_message_completed', turn_id: 't1', status: 'succeeded', payload: { text: '检查完成。' } },
      { sequence: 5, type: 'run_finished', turn_id: 't1', status: 'succeeded', created_at: '2026-10-11T01:00:14.400Z', payload: { usage: { duration_ms: 14_400 } } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const log = screen.getByTestId('execution-log');
    expect(log.textContent).toContain('思考过程 · 14 秒');
    expect(log.querySelector('button[aria-expanded]')).toBeNull();
    expect(log.querySelector('[aria-label="模型思考过程"]')).toBeNull();
  });

  it('真实思考流自动展开，并在最终回答开始时收起，思考段落错峰入场', () => {
    vi.useFakeTimers();
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查工具路由' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-11T01:00:00.000Z', payload: {} },
      { sequence: 3, type: 'assistant_thinking_delta', turn_id: 't1', payload: { activity: 'thinking', thinking_delta: '先核对工具声明。\n\n再确认实际通道。' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const log = screen.getByTestId('execution-log');
    const disclosure = log.querySelector('button[aria-expanded]')!;
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    expect(disclosure.textContent).toContain('思考');
    expect(disclosure.textContent).not.toContain('Thinking');
    act(() => vi.advanceTimersByTime(800));
    expect(disclosure.getAttribute('aria-expanded')).toBe('true');
    const panel = document.getElementById(disclosure.getAttribute('aria-controls')!)!;
    expect(panel.style.gridTemplateRows).toBe('1fr');
    expect(panel.getAttribute('aria-hidden')).toBe('false');
    expect(log.querySelector('button [role="status"]')?.className).toContain('agent-activity-shimmer');
    const paragraphs = [...log.querySelectorAll('[aria-label="模型思考过程"] p')];
    expect(paragraphs).toHaveLength(2);
    expect(paragraphs[0].getAttribute('style')).toContain('fade-up');
    expect(paragraphs[1].getAttribute('style')).toContain('120ms');
    expect(log.querySelector('.bg-line')?.getAttribute('style')).toContain('500ms');

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 4,
        type: 'assistant_message_delta',
        turn_id: 't1',
        payload: { text_delta: '检查完成。' },
      });
    });
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    expect(panel.style.gridTemplateRows).toBe('0fr');
    expect(panel.getAttribute('aria-hidden')).toBe('true');

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 5,
        type: 'run_finished',
        status: 'succeeded',
        turn_id: 't1',
        created_at: '2026-10-11T01:00:04.000Z',
        payload: { usage: { duration_ms: 4_000 } },
      });
    });
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    expect([...log.querySelectorAll('span')].find((span) => span.textContent === '思考过程 · 4 秒')?.getAttribute('style'))
      .toContain('fade-in');
  });

  it('展开思考记录时显示专用 thinking_delta 文本', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查工具路由' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-11T01:00:00.000Z', payload: {} },
      { sequence: 3, type: 'assistant_thinking_delta', turn_id: 't1', payload: { activity: 'thinking', thinking_delta: '先核对路由状态，再判断下一步。' } },
      { sequence: 4, type: 'assistant_message_completed', turn_id: 't1', status: 'succeeded', payload: { text: '检查完成。' } },
      { sequence: 5, type: 'run_finished', turn_id: 't1', status: 'succeeded', created_at: '2026-10-11T01:00:14.400Z', payload: { usage: { duration_ms: 14_400 } } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const log = screen.getByTestId('execution-log');
    fireEvent.click(log.querySelector('button[aria-expanded]')!);
    expect(log.querySelector('[aria-label="模型思考过程"]')?.textContent).toContain('先核对路由状态，再判断下一步。');
  });

  it('工具调用显示在 Thought 下方，不能替换原有思考标题', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查工具路由' } },
      { sequence: 2, type: 'run_started', turn_id: 't1', created_at: '2026-10-11T01:00:00.000Z', payload: {} },
      { sequence: 3, type: 'assistant_thinking_delta', turn_id: 't1', payload: { activity: 'thinking', thinking_delta: '先核对可用能力。' } },
      { sequence: 4, type: 'tool_requested', turn_id: 't1', payload: { tool_name: 'read_file', tool_call_id: 'call-1', args: { path: 'draft.md' } } },
      { sequence: 5, type: 'tool_finished', turn_id: 't1', status: 'succeeded', payload: { tool_name: 'read_file', tool_call_id: 'call-1', outcome: 'success' } },
      { sequence: 6, type: 'assistant_message_completed', turn_id: 't1', status: 'succeeded', payload: { text: '检查完成。' } },
      { sequence: 7, type: 'run_finished', turn_id: 't1', status: 'succeeded', created_at: '2026-10-11T01:00:07.000Z', payload: { usage: { duration_ms: 7_000 } } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const thought = screen.getByTestId('execution-log');
    expect(thought.textContent).toContain('思考过程 · 7 秒');
    expect(thought.textContent).not.toContain('Ran 1 tool');
    const chips = screen.getByTestId('tool-call-chips');
    expect(chips.textContent).toContain('工具调用 · 1');
    expect(chips.querySelector('button[aria-expanded]')?.getAttribute('aria-expanded')).toBe('false');
    expect(Boolean(thought.compareDocumentPosition(chips) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
  });

  it('把只读子 Agent 显示在发起它的委派工具详情下', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '检查这段设定' } },
      {
        sequence: 2,
        type: 'tool_requested',
        turn_id: 't1',
        payload: {
          tool_name: 'delegate_readonly_analysis',
          tool_call_id: 'call-agent-1',
          args: { instruction: '查看地图资料' },
        },
      },
      {
        sequence: 3,
        type: 'tool_requested',
        turn_id: 't1',
        payload: {
          tool_name: 'delegate_readonly_analysis',
          tool_call_id: 'call-agent-2',
          args: { instruction: '核对人物设定是否前后一致' },
        },
      },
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
                childRuns: [{
                  child_run_id: 'child-1',
                  tool_call_id: 'call-agent-2',
                  status: 'running',
                  profile: 'readonly-analysis',
                  instruction: '核对人物设定是否前后一致',
                  tools: [],
                  material_refs: [],
                  budget_unit: 'model_requests',
                  budget_reserved: 2,
                  budget_used: 1,
                  result: null,
                }],
              },
            },
          },
        },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByRole('button', { name: /工具调用/ }));
    const delegateButtons = screen.getAllByRole('button', { name: /委派/ });
    fireEvent.click(delegateButtons[0]);
    fireEvent.click(delegateButtons[1]);

    const association = screen.getByTestId('child-agent-association');
    expect(association.textContent).toContain('只读分析子 Agent');
    expect(association.textContent).toContain('正在分析');
    expect(association.textContent).toContain('核对人物设定是否前后一致');
    expect(screen.getByTestId('tool-call-detail-call-agent-1').contains(association)).toBe(false);
    expect(screen.getByTestId('tool-call-detail-call-agent-2').contains(association)).toBe(true);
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
  it('先展示作者摘要，将工具参数与绑定版本放在可展开的技术详情中', () => {
    seedApproval({ interaction_id: 'author-first', tool_name: 'write_material_change', args: { path: '人物/顾宁.md', expected_hash: 'bound-version', entity_id: 'entity-private-id' }, preview: { summary: '补齐顾宁的动机', target: '人物/顾宁.md', before: { summary: '旧简介' }, after: { summary: '新简介' }, changed_fields: ['summary'] } });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByRole('region', { name: '变更摘要' }).textContent).toContain('补齐顾宁的动机');
    const technical = screen.getByText('技术详情').closest('details')!;
    expect(technical.open).toBe(false);
    expect(technical.textContent).toContain('write_material_change');
    expect(technical.textContent).toContain('bound-version');
    fireEvent.click(screen.getByText('技术详情'));
    expect(technical.open).toBe(true);
    expect(screen.getByRole('button', { name: '批准' })).toBeTruthy();
  });
  it('恢复时要求作者重新核对预览，但不显示内部恢复码', () => {
    seedApproval({
      interaction_id: 'int_resume',
      tool_name: 'write_chapter',
      args: { path: '章节/第八章.md' },
      preview: '新的正文预览',
      revalidation_code: 'approval_revalidation_required',
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const item = screen.getByTestId('approval-item');
    expect(item.textContent).toContain('原审批无法与当前调用逐项核对，请先重新检查下方预览，再决定是否批准。');
    expect(item.textContent).not.toContain('approval_revalidation_required');
  });

  it('说出这一笔要改哪个目标、绑的是哪个版本', () => {
    seedApproval({
      interaction_id: 'int_1',
      tool_name: 'write_chapter',
      args: { path: '章节/第八章.md', expected_hash: 'a1b2c3d4e5f6a7b8' },
      version: 3,
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const detail = screen.getByTestId('interaction-detail');
    const dock = screen.getByTestId('approval-dock');
    expect(dock.className).toContain('justify-center');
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

  it('结构化的正典写入预览只展示批准所需的差异，并可展开核对', () => {
    seedApproval({
      interaction_id: 'int_material',
      tool_name: 'write_material_change',
      args: { entity_id: 'ent_place_1', source_revision: 'rev_1', changes: { summary: '新简介' } },
      preview: {
        operation: 'entity_change',
        summary: '授权后直接写入故事正典，并记录 Story Commit。',
        target: 'ent_place_1',
        before: { summary: '旧简介' },
        after: { summary: '新简介' },
        changed_fields: ['summary'],
        approval_baseline: { source_fingerprint: 'private-fingerprint' },
      },
    });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const item = screen.getByTestId('approval-item');
    expect(screen.queryByTestId('approval-preview')).toBeNull();
    expect(item.textContent).not.toContain('private-fingerprint');

    fireEvent.click(screen.getByRole('button', { name: /展开完整预览/ }));
    const preview = screen.getByTestId('approval-preview');
    expect(preview.textContent).toContain('授权后直接写入故事正典，并记录 Story Commit。');
    expect(preview.textContent).toContain('旧简介');
    expect(preview.textContent).toContain('新简介');
    expect(preview.textContent).not.toContain('private-fingerprint');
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

    expect(await screen.findByText('写入章节正文')).toBeTruthy();
    expect(screen.getByText('notes/ch08.md')).toBeTruthy();
    expect(screen.getByText('替换第八章结尾')).toBeTruthy();
    expect(screen.getByText('读取文件')).toBeTruthy();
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
    await screen.findByText('读取文件');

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
    expect(streamLabel('live', 'running')).toBe('已连接');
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
    // 这里只钉住"用的是正文档 token"，别退回界面档（text-ui = 14px）。
    expect(body.className).toMatch(/(^|\s)text-body(\s|$)/);
    // 行内码是 `[&_code]:text-ui`，所以只能匹配裸类名，不能整串包含判断。
    expect(body.className).not.toMatch(/(^|\s)text-ui(\s|$)/);
  });

  it('正文里的 GFM 表格渲染成带滚动容器与表头/单元格样式的真表格', () => {
    seedAnswer(
      [
        '| 章 | 指标 | 改前 | 改后 |',
        '| --- | --- | --- | --- |',
        '| 八 | 逗号密度信号 | 1 条 | 0 条 |',
        '| 二 | 对话占比 | 0% | 4.0% |',
      ].join('\n'),
    );
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    const wrap = body.querySelector('.preview-table-wrap');
    expect(wrap).not.toBeNull();
    const table = wrap?.querySelector('table');
    expect(table).not.toBeNull();
    expect([...(table?.querySelectorAll('thead th') ?? [])].map((cell) => cell.textContent)).toEqual([
      '章',
      '指标',
      '改前',
      '改后',
    ]);
    expect(table?.querySelectorAll('tbody tr')).toHaveLength(2);
    expect(body.className).toContain('[&_table]:');
    expect(body.className).toContain('[&_th]:');
    expect(body.className).toContain('[&_td]:');
  });

  it('中文标点紧邻粗体、任务清单、标题层级、代码块与行内语义样式都能正确排版', () => {
    seedAnswer(
      [
        '#### 四级标题',
        '##### 五级标题',
        '###### 六级标题',
        '',
        '**第二章对话占比 4%、第九章 11.3%，仍明显低于全书其他章（20–50%）。**第二章是单人戏。',
        '',
        '- [x] 已完成项',
        '- [ ] 待办项',
        '',
        '| 列一 | 居中 | 右对齐 |',
        '| :--- | :---: | ---: |',
        '| 甲 | 乙 | 10 |',
        '',
        '```ts',
        'const count = 1;',
        '```',
        '',
        '<mark>高亮</mark> <ins>新增</ins> ~~删除~~ <u>下划线</u> H<sub>2</sub>O x<sup>2</sup>',
      ].join('\n'),
    );
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    expect(body.querySelector('h4')?.textContent).toBe('四级标题');
    expect(body.querySelector('h5')?.textContent).toBe('五级标题');
    expect(body.querySelector('h6')?.textContent).toBe('六级标题');
    expect(body.querySelector('strong')?.textContent).toBe(
      '第二章对话占比 4%、第九章 11.3%，仍明显低于全书其他章（20–50%）。',
    );
    expect(body.textContent).not.toContain('**');
    expect(body.querySelectorAll('input[type="checkbox"]')).toHaveLength(2);
    expect(body.querySelector('thead th:nth-child(2)')?.getAttribute('align')).toBe('center');
    expect(body.querySelector('thead th:nth-child(3)')?.getAttribute('align')).toBe('right');
    const codeWrap = body.querySelector('.preview-code-wrap');
    expect(codeWrap?.getAttribute('data-code-lang')).toBe('ts');
    expect(codeWrap?.querySelector('button[aria-label="复制代码"]')).not.toBeNull();
    expect(body.className).toContain('[&_h4]:');
    expect(body.className).toContain('[&_pre]:text-ui');
    expect(body.className).toContain('[&_.preview-blocked]:');
    expect(body.className).toContain('[&_mark]:');
    expect(body.className).toContain('[&_ins]:');
    expect(body.className).toContain('[&_sup]:');
    expect(body.className).toContain('[&_sub]:');
    expect(body.className).toContain('[&_s]:');
    expect(body.className).toContain('[&_u]:');
    expect(body.className).toContain('[&_img]:');
    expect(body.className).toContain('[&_a]:text-accent');
    expect(body.className).toContain('[overflow-wrap:anywhere]');
    expect(body.className).toContain('[&_th[align=center]]:text-center');
    expect(body.className).toContain('[&_th[align=right]]:text-right');
  });

  it('回答里的内部文档链接点击后交给 onOpenDocument，不触发空锚点跳转', () => {
    const onOpenDocument = vi.fn();
    seedAnswer('详见 [[第二章]] 的改动。');
    render(<Timeline projectId="alpha" sessionId="s1" onOpenDocument={onOpenDocument} />);
    const link = screen.getByTestId('answer-body').querySelector('a[data-preview-link="internal"]') as HTMLAnchorElement;
    expect(link).not.toBeNull();
    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    const notCancelled = link.dispatchEvent(click);
    expect(notCancelled).toBe(false);
    expect(onOpenDocument).toHaveBeenCalledWith('第二章.md');
  });

  it('回答正文的受控 yanxu 链接点击后交给 onOpenAppLink', () => {
    const onOpenAppLink = vi.fn();
    seedAnswer('详见 [审阅提案](yanxu://version/proposals?proposal=bp_1)。');
    render(<Timeline projectId="alpha" sessionId="s1" onOpenAppLink={onOpenAppLink} />);
    const link = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]') as HTMLAnchorElement;
    expect(link).not.toBeNull();
    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    expect(link.dispatchEvent(click)).toBe(false);
    expect(onOpenAppLink).toHaveBeenCalledWith({ kind: 'version-proposals', proposalId: 'bp_1' });
  });

  it('同一句里的多个受控链接各自触发正确目标', () => {
    const onOpenAppLink = vi.fn();
    seedAnswer(
      '[蓝图](yanxu://blueprint/chapter/ch_1?tab=workflow) 和 [交付](yanxu://delivery?chapter=ch_1&issue=chapter_not_completed)',
    );
    render(<Timeline projectId="alpha" sessionId="s1" onOpenAppLink={onOpenAppLink} />);
    const links = [...screen.getByTestId('answer-body').querySelectorAll('a[data-preview-link="app"]')];
    expect(links).toHaveLength(2);
    links[0].dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    links[1].dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(onOpenAppLink).toHaveBeenNthCalledWith(1, {
      kind: 'blueprint-chapter', chapterId: 'ch_1', tab: 'workflow',
    });
    expect(onOpenAppLink).toHaveBeenNthCalledWith(2, {
      kind: 'delivery', chapterId: 'ch_1', issue: 'chapter_not_completed',
    });
  });

  it('非法 yanxu 链接在回答正文里降级为纯文本', () => {
    seedAnswer('[坏链接](yanxu://version/proposals?project_id=other)');
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const body = screen.getByTestId('answer-body');
    expect(body.querySelector('a[data-preview-link="app"]')).toBeNull();
    expect(body.textContent).toContain('坏链接');
    expect(body.textContent).not.toContain('project_id');
  });

  it('流式回答里的受控链接在结束前不可点，结束后可点', async () => {
    const onOpenAppLink = vi.fn();
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '给我链接。' } },
      {
        sequence: 2,
        type: 'assistant_message_delta',
        turn_id: 't1',
        payload: { text_delta: '[审阅提案](yanxu://version/proposals?proposal=bp_1)' },
      },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" onOpenAppLink={onOpenAppLink} />);
    const streamingLink = await waitFor(() => {
      const link = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]');
      expect(link).not.toBeNull();
      return link as HTMLAnchorElement;
    });
    streamingLink.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(onOpenAppLink).not.toHaveBeenCalled();

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded', payload: {},
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('answer-body').getAttribute('aria-live')).toBeNull();
    });
    const doneLink = screen.getByTestId('answer-body').querySelector('a[data-preview-link="app"]') as HTMLAnchorElement;
    doneLink.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    expect(onOpenAppLink).toHaveBeenCalledWith({ kind: 'version-proposals', proposalId: 'bp_1' });
  });

  it('继续追问的候选文案不把 yanxu URL 抽进去', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '给下一步。' } },
      {
        sequence: 2,
        type: 'assistant_message_delta',
        turn_id: 't1',
        payload: { text_delta: '## [审阅提案](yanxu://version/proposals?proposal=bp_1)\n\n正文。' },
      },
      { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded', payload: {} },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const followUps = screen.getByText('继续追问').parentElement as HTMLElement;
    expect(followUps.textContent).toContain('审阅提案');
    expect(followUps.textContent).not.toContain('yanxu://');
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

describe('结构化资料采用结果', () => {
  it('直接显示部分采用和已确认提交，不能把工具成功当成全部完成', async () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '采用这些提案' } },
      { sequence: 2, type: 'tool_requested', turn_id: 't1', payload: { tool_call_id: 'apply-1', tool_name: 'apply_story_proposals', args: {} } },
      {
        sequence: 3,
        type: 'tool_finished',
        status: 'succeeded',
        turn_id: 't1',
        payload: {
          tool_call_id: 'apply-1',
          tool_name: 'apply_story_proposals',
          outcome: 'success',
          result: {
            business_result: {
              schema_version: 1,
              kind: 'story_proposal_apply',
              state: 'partial',
              requested_count: 3,
              committed_count: 1,
              already_committed_count: 0,
              failed_count: 1,
              not_attempted_count: 1,
              complete: false,
              applied: [{ proposal_id: 'proposal-a', status: 'committed', commit_id: 'commit-a' }],
              failed: [{ proposal_id: 'proposal-b', code: 'proposal_conflict' }],
              not_attempted_proposal_ids: ['proposal-c'],
            },
          },
        },
      },
      { sequence: 4, type: 'run_succeeded', turn_id: 't1', payload: {} },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    const tools = await screen.findByTestId('tool-call-chips');
    fireEvent.click(within(tools).getByRole('button', { name: /工具调用/ }));
    fireEvent.click(within(tools).getByRole('button', { name: /写入/ }));

    const businessResult = await screen.findByTestId('story-apply-business-result');
    expect(businessResult.textContent).toContain('部分采用');
    expect(businessResult.textContent).toContain('新写入 1 项');
    expect(businessResult.textContent).toContain('1 项失败');
    expect(businessResult.textContent).toContain('1 项未尝试');
    expect(businessResult.textContent).toContain('commit-a');
    expect(businessResult.textContent).not.toContain('全部完成');
  });
});

describe('Agent 能力状态', () => {
  const capabilityStatus = (overrides: Record<string, unknown> = {}) => ({
    status_schema_version: 1,
    request_id: 'cap_00000000000000000000000000000001',
    source_tool_call_id: 'discover-1',
    capability: 'materials.apply',
    declaration_state: 'queued',
    reason_code: 'awaiting_batch_boundary',
    approval_requirement: 'required_by_mode',
    next_action: 'wait_batch',
    exposure_version: 4,
    status_sequence: 2,
    ...overrides,
  });

  it('能力状态事件保留在前端流数据中，但 Agent 对话不显示状态卡片', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      {
        sequence: 2,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'blocked',
          reason_code: 'not_eligible_for_turn',
          approval_requirement: 'none_by_mode',
          next_action: 'restate_task',
        }),
      },
      { sequence: 3, type: 'run_succeeded', turn_id: 't1', payload: {} },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(container.textContent).not.toContain('本轮未开放采用资料提案');
    expect(container.textContent).not.toContain('查看状态详情');
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses))
      .toEqual([expect.objectContaining({ declaration_state: 'blocked', reason_code: 'not_eligible_for_turn' })]);
  });

  it('queued 更新到 active 仍保留在流数据中，但不显示能力状态卡或虚假审批卡', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      { sequence: 2, type: 'capability_status_changed', turn_id: 't1', payload: capabilityStatus() },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(screen.queryByRole('button', { name: /批准|拒绝/ })).toBeNull();
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses)[0])
      .toEqual(expect.objectContaining({ declaration_state: 'queued' }));

    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 3,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'active',
          reason_code: 'declarations_activated',
          next_action: 'continue',
          exposure_version: 5,
          status_sequence: 3,
        }),
      });
    });

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(container.textContent).not.toContain('查看状态详情');
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses)[0])
      .toEqual(expect.objectContaining({ declaration_state: 'active', reason_code: 'declarations_activated' }));
  });

  it('未知能力状态保留在流数据中，不呈现在 Agent 对话里', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      {
        sequence: 2,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'unknown',
          reason_code: 'future_reason_code',
          approval_requirement: 'unknown',
          next_action: 'inspect_status',
        }),
      },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(container.textContent).not.toContain('future_reason_code');
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses)[0])
      .toEqual(expect.objectContaining({ declaration_state: 'unknown', reason_code: 'future_reason_code' }));
  });

  it('Provider 超时只结束回合，不抹掉已经生效的能力事实', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      {
        sequence: 2,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'active',
          reason_code: 'declarations_activated',
          next_action: 'continue',
          exposure_version: 5,
          status_sequence: 2,
        }),
      },
      {
        sequence: 3,
        type: 'run_failed',
        status: 'failed',
        turn_id: 't1',
        payload: { code: 'provider_timeout', message: '模型服务超时' },
      },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(container.textContent).toContain('provider_timeout');
    expect(container.textContent).toContain('模型服务超时');
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses)[0])
      .toEqual(expect.objectContaining({ declaration_state: 'active' }));
  });

  it('能力状态不显示时，同回合的已完成写入仍然可见', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: {} },
      {
        sequence: 2,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'blocked',
          reason_code: 'dependency_unavailable',
          approval_requirement: 'none_by_mode',
          next_action: 'configure_dependency',
          status_sequence: 2,
        }),
      },
      {
        sequence: 3,
        type: 'tool_requested',
        turn_id: 't1',
        payload: { tool_name: 'write_chapter', tool_call_id: 'write-call', args: { chapter_id: 'chapter-1' } },
      },
      {
        sequence: 4,
        type: 'tool_finished',
        status: 'succeeded',
        turn_id: 't1',
        payload: {
          tool_name: 'write_chapter',
          tool_call_id: 'write-call',
          outcome: 'success',
          result: { operation_id: 'write-op-1', commit_id: 'commit-1' },
        },
      },
      { sequence: 5, type: 'run_finished', status: 'succeeded', turn_id: 't1', payload: {} },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    const log = screen.getByTestId('tool-call-chips');
    fireEvent.click(within(log).getByRole('button', { name: /工具调用/ }));
    fireEvent.click(within(log).getByRole('button', { name: /write_chapter/ }));
    expect(log.textContent).toContain('工具调用已完成');
    expect(container.textContent).not.toMatch(/本轮.*未写入/);
  });

  it('未知声明枚举不生成状态卡，且原始状态值仍留在流数据中', () => {
    seed([
      {
        sequence: 1,
        type: 'capability_status_changed',
        turn_id: 't1',
        payload: capabilityStatus({
          declaration_state: 'future_state',
          reason_code: 'future_reason_code',
          status_sequence: 1,
        }),
      },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('capability-status-summary')).toBeNull();
    expect(container.textContent).not.toContain('future_reason_code');
    expect(Object.values(useAgentStore.getState().streams.s1.projection.turns.t1.capabilityStatuses)[0])
      .toEqual(expect.objectContaining({ declaration_state: 'future_state', reason_code: 'future_reason_code' }));
  });
});

describe('外部（MCP）未知操作：核对由服务端证据决定', () => {
  const externalOperation = (verification?: { remote_name: string }) => ({
    operation_id: 'op-ext',
    turn_id: 't1',
    tool_name: 'mcp.demo.bump.544657016b3b',
    status: 'outcome_unknown',
    preview: {
      operation: 'external_action',
      summary: '调用外部工具 bump',
      target: 'bump',
      mcp_binding: {
        kind: 'mcp',
        server_id: 'demo',
        remote_tool: 'bump',
        ...(verification ? { verification } : {}),
      },
    },
  });

  it('点击「核对服务端证据」把结论交给服务端（不带作者判定）', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [externalOperation({ remote_name: 'read_counter' }) as unknown as AgentOperationRow],
    });
    vi.mocked(reconcileOperation).mockResolvedValueOnce({
      kind: 'ok',
      operation: {
        ...externalOperation({ remote_name: 'read_counter' }),
        status: 'reconciled',
        result: { reconciled_as: 'applied' },
      } as unknown as AgentOperationRow,
      turn: { id: 't1' },
    } as ReconcileResult);

    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    const verify = await screen.findByRole('button', { name: '核对服务端证据' });
    // 外部操作没有「已经落地 / 没有落地」两个按钮：作者不能自己宣布结果。
    expect(screen.queryByRole('button', { name: '已经落地' })).toBeNull();
    expect(screen.queryByRole('button', { name: '没有落地' })).toBeNull();

    fireEvent.click(verify);

    await waitFor(() => expect(reconcileOperation).toHaveBeenCalledTimes(1));
    expect(vi.mocked(reconcileOperation).mock.calls[0][1]).toMatchObject({
      operationId: 'op-ext',
      decision: null,
    });
    const verdict = await screen.findByText(/已按服务端证据对账：已经落地/);
    expect(verdict.textContent).toContain('不是点击本身');
  });

  it('项目没有核对证据时只说明「保持结果未知」，不给按钮', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [externalOperation() as unknown as AgentOperationRow],
    });

    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    expect(await screen.findByText(/项目未配置核对证据/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '核对服务端证据' })).toBeNull();
    expect(reconcileOperation).not.toHaveBeenCalled();
  });

  it('证据不足被服务端拒绝时，这一笔仍是结果未知', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [externalOperation({ remote_name: 'read_counter' }) as unknown as AgentOperationRow],
    });
    vi.mocked(reconcileOperation).mockResolvedValueOnce({
      kind: 'refused',
      detail: 'insufficient_evidence: the verification tool answered nothing',
    });

    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));
    fireEvent.click(await screen.findByRole('button', { name: '核对服务端证据' }));

    const verdict = await screen.findByText(/未核对：insufficient_evidence/);
    expect(verdict.textContent).toContain('仍是结果未知');
  });

  it('非自动核对范围内的写工具在结果未知时给出中文指引，不留空白操作区', async () => {
    seedUnknownTurn();
    vi.mocked(fetchTurnOperations).mockResolvedValueOnce({
      kind: 'ok',
      operations: [{
        operation_id: 'op_mat_1',
        tool_name: 'write_material_change',
        status: 'outcome_unknown',
        preview: { target: '人物/沈青', summary: '更新简介' },
      } as unknown as AgentOperationRow],
    });

    render(<Timeline projectId="alpha" sessionId="s1" />);
    fireEvent.click(screen.getByRole('button', { name: /查这一笔的落盘记录/ }));

    expect(await screen.findByText('修改故事资料')).toBeTruthy();
    expect(screen.getByText(/暂不支持自动核对/)).toBeTruthy();
  });
});

/**
 * 2026-11-22 审计 P2-11：每个流事件都会重渲染全部回合。
 *
 * `Timeline` 2826 行、全库只有 1 个 `memo()`；`TurnRow` 没有 memo，`eventsByTurn`
 * 每次渲染都新建 Map，于是新事件进来时**所有**历史回合都跟着重渲染。
 * 这里钉住"只重渲染变化的那一回合"。
 */
describe('回合渲染范围', () => {
  it('新事件只重渲染它所属的回合，历史回合不跟着重渲染', () => {
    // 用 `projectTurnTranscript` 的调用次数当"这一回合渲染了几次"的探针：
    // 它在 `TurnRow` 的 `useMemo` 里，每次渲染都会重新求值一次。
    const spy = vi.spyOn(turnTranscript, 'projectTurnTranscript');
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1' },
      { sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '第一回合的回答。' } },
      { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded' },
      { sequence: 4, type: 'run_started', turn_id: 't2' },
    ]);
    const { container } = render(<Timeline projectId="alpha" sessionId="s1" />);
    const firstTurn = container.querySelector('[data-turn="t1"]')!;
    expect(firstTurn).toBeTruthy();
    const before = spy.mock.calls.length;

    // 给第二个回合追加一个事件：只有 t2 该重渲染，t1 不该。
    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 5,
        type: 'assistant_message_delta',
        turn_id: 't2',
        payload: { text_delta: '第二回合的回答。' },
      });
    });
    const rendered = spy.mock.calls.length - before;
    spy.mockRestore();
    // 两个回合都在场：整列重渲染会求值 2 次以上；只重渲染 t2 是 1 次。
    expect(rendered, `一次事件让 ${rendered} 个回合重渲染了`).toBeLessThanOrEqual(1);
  });
});

/**
 * 2026-11-23 审计 P2-5：流式回答没有 live region。
 *
 * 读屏用户听不到回答在增长 —— 全库 10 处 `aria-live`，`answer-body` 不在其中。
 * 但**已完成的回答不能有**：那会让读屏在每次重渲染时整段重读。
 */
describe('流式回答的可访问性', () => {
  it('流式中的回答是 live region，完成后不是', async () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1' },
      { sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '正在写。' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const streaming = await screen.findByTestId('answer-body');
    expect(streaming.getAttribute('aria-live')).toBe('polite');

    act(() => {
      useAgentStore.getState().ingestEvent('s1', { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded' } as never);
    });
    await waitFor(() => {
      const done = screen.getByTestId('answer-body');
      expect(done.getAttribute('aria-live')).toBeNull();
    });
  });
});

describe('本轮被挡的记忆', () => {
  it('says how many memories were withheld and why', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '继续写' } },
      {
        sequence: 2,
        type: 'memory_scope',
        turn_id: 't1',
        status: 'withheld',
        payload: { withheld: [{ reason: '视角范围' }], unjudged_prose: 1 },
      },
      { sequence: 3, type: 'assistant_message_completed', turn_id: 't1', payload: { text: '好。' } },
      { sequence: 4, type: 'run_finished', turn_id: 't1', status: 'succeeded' },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    const notice = screen.getByTestId('memory-scope-notice');
    expect(notice.textContent).toContain('2 条被挡');
    expect(notice.textContent).toContain('视角范围');
  });

  it('stays absent when nothing was withheld', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '继续写' } },
      { sequence: 2, type: 'assistant_message_completed', turn_id: 't1', payload: { text: '好。' } },
      { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded' },
    ]);

    render(<Timeline projectId="alpha" sessionId="s1" />);

    expect(screen.queryByTestId('memory-scope-notice')).toBeNull();
  });
});

describe('Agent 交互体验增强（Timeline 与待审队列）', () => {
  it('向上翻阅时显示回到底部按钮，点击后恢复跟随滚动', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '继续写' } },
      { sequence: 2, type: 'assistant_message_delta', turn_id: 't1', payload: { text_delta: '正在写正文。' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const list = screen.getByRole('list', { name: '任务记录' }) as HTMLOListElement;
    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 1000 });
    Object.defineProperty(list, 'clientHeight', { configurable: true, value: 400 });
    Object.defineProperty(list, 'scrollTop', { configurable: true, writable: true, value: 100 });
    fireEvent.scroll(list);

    const jump = screen.getByRole('button', { name: /回到底部/ });
    fireEvent.click(jump);
    expect(list.scrollTop).toBe(1000);
    expect(screen.queryByRole('button', { name: /回到底部/ })).toBeNull();
  });

  it('提问卡片放宽至 max-w-xl，且多条审批队列显示预览条', () => {
    seedQuestion();
    const { unmount } = render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByTestId('interaction-detail').className).toContain('max-w-xl');
    unmount();

    seed([]);
    const projection = reduceTimeline({
      turns: [{
        id: 't-multi', status: 'waiting_user', prompt: '批量更新',
        pending_interaction: {
          kind: 'approval',
          items: [
            { kind: 'approval', interaction_id: 'i1', tool_name: 'write_file', tool_call_id: 'c1', args: { path: 'a.md' }, preview: { summary: '写入 a.md', target: 'a.md' } },
            { kind: 'approval', interaction_id: 'i2', tool_name: 'write_chapter', tool_call_id: 'c2', args: { path: 'ch1.md' }, preview: { summary: '写入第一章', target: 'ch1.md' } },
          ],
        },
      }],
    });
    useAgentStore.setState({ streams: { s1: { sessionId: 's1', status: 'live', detail: null, projection } } });
    const r2 = render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByTestId('approval-queue-overview').textContent).toContain('2 项');
    expect(screen.getByTestId('approval-queue-overview').textContent).toContain('ch1.md');
    r2.unmount();

    seed([]);
    const fallbackProjection = reduceTimeline({
      turns: [{
        id: 't-multi-fb', status: 'waiting_user', prompt: '队列中文工具名',
        pending_interaction: {
          kind: 'approval',
          items: [
            { kind: 'approval', interaction_id: 'i1', tool_name: 'write_file', tool_call_id: 'c1', args: { path: 'a.md' } },
            { kind: 'approval', interaction_id: 'i2', tool_name: 'read_story_custom_note', tool_call_id: 'c2', args: {} },
          ],
        },
      }],
    });
    useAgentStore.setState({ streams: { s1: { sessionId: 's1', status: 'live', detail: null, projection: fallbackProjection } } });
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByTestId('approval-queue-overview').textContent).not.toContain('read_story_custom_note');
  });

  it('带工具调用的已完成回答提供「填入输入框重问」方便微调重发', () => {
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '把第一章改得更紧凑' } },
      { sequence: 2, type: 'tool_requested', turn_id: 't1', payload: { tool_name: 'read_chapter', tool_call_id: 'c1' } },
      { sequence: 3, type: 'tool_finished', turn_id: 't1', status: 'succeeded', payload: { tool_name: 'read_chapter', tool_call_id: 'c1', outcome: 'success' } },
      { sequence: 4, type: 'assistant_message_completed', turn_id: 't1', payload: { text: '已经读过第一章，建议如下。' } },
      { sequence: 5, type: 'run_finished', turn_id: 't1', status: 'succeeded' },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);

    const reuse = screen.getByRole('button', { name: '将本轮要求填入输入框重问' });
    fireEvent.click(reuse);
    expect(useAgentStore.getState().composerRequest?.text).toBe('把第一章改得更紧凑');
  });

  it('W2D-T4: 区分上下文超长、服务繁忙超时与模型未配置，并给出对应主按钮', () => {
    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't1', payload: { prompt: '长文续写' } },
      { sequence: 2, type: 'run_failed', turn_id: 't1', payload: { code: 'provider_context_overflow', message: 'context too long provider=openai' } },
    ]);
    const { unmount } = render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
    expect(screen.getByText(/本轮对话上下文已超出模型上限/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '压缩上下文' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '配置模型' })).toBeNull();
    unmount();

    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't2', payload: { prompt: '重试请求' } },
      { sequence: 2, type: 'run_failed', turn_id: 't2', payload: { code: 'provider_rate_limited', message: '429 rate limited provider=openai' } },
    ]);
    const { unmount: unmount2 } = render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
    expect(screen.getByText(/模型服务繁忙/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '配置模型' })).toBeNull();
    unmount2();

    seed([
      { sequence: 1, type: 'run_queued', turn_id: 't3', payload: { prompt: '未配置' } },
      { sequence: 2, type: 'run_failed', turn_id: 't3', payload: { code: 'provider_timeout', message: 'request timed out' } },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" onOpenSettings={() => {}} />);
    expect(screen.getByText(/模型服务超时/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '配置模型' })).toBeNull();
  });

  it('W2D-T2: AnswerFooter 提供「插入到文稿」把回复写入当前可写文档草稿', async () => {
    const { useDocumentsStore } = await import('../../state/documents');
    useDocumentsStore.getState().reset();
    useDocumentsStore.getState().openDocument({ documentId: 'doc-w2d', path: '第一章.md', content: '已有正文。', fingerprint: 'fp-1' });
    seed([
      { sequence: 1, type: 'run_started', turn_id: 't1', payload: { prompt: '续写一段' } },
      { sequence: 2, type: 'assistant_message_completed', turn_id: 't1', payload: { text: '夜色沉入檐角。' } },
      { sequence: 3, type: 'run_finished', turn_id: 't1', status: 'succeeded' },
    ]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    const btn = screen.getByRole('button', { name: '插入到当前文稿' });
    fireEvent.click(btn);
    expect(useDocumentsStore.getDraft('doc-w2d')?.draft).toBe('已有正文。\n\n夜色沉入檐角。');
    expect(useDocumentsStore.getDraft('doc-w2d')?.dirty).toBe(true);
    expect(await screen.findByText('已插入到当前文稿草稿')).toBeTruthy();
    useDocumentsStore.getState().reset();
  });

  it('W2D-T5: 断线重试状态条提供「立即重连」按钮', () => {
    seed([]);
    useAgentStore.setState((state) => ({
      streams: {
        ...state.streams,
        s1: { ...state.streams.s1, status: 'retry', detail: 'network' },
      },
    }));
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByRole('button', { name: '立即重连' })).toBeTruthy();
  });
});
