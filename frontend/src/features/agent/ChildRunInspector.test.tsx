import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  cancelChildRun,
  cancelTurnChildRuns,
  sendChildMessage,
  fetchChildTranscript,
  readChildResult,
} from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import { useAgentStore } from '../../state/agent';
import { useChildInspectorStore } from '../../state/childInspector';
import { ChildRunInspector } from './ChildRunInspector';

vi.mock('../../services/agent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/agent')>();
  return {
    ...actual,
    fetchChildTranscript: vi.fn(),
    readChildResult: vi.fn(),
    cancelChildRun: vi.fn(),
    cancelTurnChildRuns: vi.fn(),
    sendChildMessage: vi.fn(),
  };
});

const fetchTranscriptMock = vi.mocked(fetchChildTranscript);
const readResultMock = vi.mocked(readChildResult);
const cancelMock = vi.mocked(cancelChildRun);

function makeChild(overrides: Partial<AgentChildRunView> = {}): AgentChildRunView {
  return {
    child_run_id: 'child-1',
    status: 'succeeded',
    profile: 'readonly-analysis',
    role: '时间线核查',
    instruction: '核对第一章到第三章时间线',
    tools: ['get_story_fact'],
    material_refs: ['entity-1'],
    budget_unit: 'model_requests',
    budget_reserved: 8,
    budget_used: 3,
    budget: {
      unit: 'model_requests',
      requested: 8,
      granted: 8,
      charged: 3,
      remaining: 5,
      limited_by_cap: false,
      finalization_used: false,
    },
    completion: 'complete',
    result: {
      findings: '时间线在第二天早晨出现冲突。',
      sources: ['entity-1', 'fact-2'],
      truncated: false,
    },
    result_version: { 'entity-1': 'rev-3' },
    checked: [{ kind: 'tool_result', tool: 'get_story_fact', ref: 'fact-2' }],
    unverified: ['第四章尚未核对'],
    ...overrides,
  };
}

function seedSession(
  sessionId: string,
  turns: Record<string, { childRuns: AgentChildRunView[]; turnId?: string; context?: Record<string, unknown> }>,
) {
  useAgentStore.setState({
    streams: {
      [sessionId]: {
        sessionId,
        status: 'live',
        detail: null,
        planWake: 0,
        projection: {
          lastSequence: 1,
          eventCursor: null,
          eventEpoch: null,
          events: [],
          historyTruncated: false,
          contextState: null,
          missingFrom: null,
          missingTo: null,
          order: Object.keys(turns),
          turns: Object.fromEntries(
            Object.entries(turns).map(([turnId, value]) => [
              turnId,
              {
                turnId: value.turnId ?? turnId,
                outcome: 'succeeded' as const,
                prompt: '核查',
                assistantText: '',
                answerFinal: true,
                firstSequence: 1,
                errorCode: null,
                errorMessage: null,
                waiting: null,
                attemptCount: 1,
                attempts: [],
                usage: null,
                canRegenerate: false,
                capabilityStatuses: {},
                childRuns: value.childRuns,
                context: value.context,
              },
            ]),
          ),
        },
      },
    },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  useChildInspectorStore.getState().closeChild();
  fetchTranscriptMock.mockResolvedValue({
    child_run_id: 'child-1',
    complete: true,
    entry_count: 6,
    thinking_count: 2,
    tool_call_count: 1,
    steps: [
      { index: 0, kind: 'task', summary: '核对第一章到第三章时间线' },
      {
        index: 1,
        kind: 'thinking',
        summary: '先检查守塔人的交接日期是否和潮汐记录一致。',
      },
      {
        index: 2,
        kind: 'thinking',
        redacted: true,
        summary: '模型返回了加密推理内容，未展开明文。',
      },
      {
        index: 3,
        kind: 'tool_call',
        tool_name: 'get_story_fact',
        call_id: 'call-1',
        summary: '{"fact_id":"fact-2"}',
      },
      {
        index: 4,
        kind: 'tool_result',
        tool_name: 'get_story_fact',
        call_id: 'call-1',
        is_error: false,
        summary: '交接日期为五月三日早晨。',
        artifact_ref: 'artifact-fact-2',
      },
      {
        index: 5,
        kind: 'steering',
        summary: '请额外确认第二章末尾的钟声时间。',
      },
      {
        index: 6,
        kind: 'assistant',
        summary: '已确认五月三日早晨存在一处时间偏差。',
      },
    ],
  });
  readResultMock.mockResolvedValue({
    text: '完整核查结论：五月三日早晨存在一处时间偏差，涉及守塔人交接与潮汐表。',
    complete: true,
    next_offset: null,
    sha256: 'abc123def456',
    char_length: 3000,
  });
  cancelMock.mockResolvedValue({ child: null, changed: true });
});

describe('<ChildRunInspector />', () => {
  it('仅为本项目对应助手显示邀请理由、模型和协作结算状态', async () => {
    seedSession('s1', { t1: {
      childRuns: [makeChild()],
      context: { creative_team_result: { status: 'partial', members: [
        { child_run_id: 'child-2', role: '伏笔核查', status: 'succeeded', reason: '另一位成员' },
        { child_run_id: 'child-1', role: '时间线核查', status: 'invalid_output',
          reason: '作者点名', provider: '本机', model: 'book-test' },
      ] } },
    } });
    useAgentStore.setState({ projectId: 'other' });
    useChildInspectorStore.getState().openChild(selected);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(screen.queryByText(/作者点名/)).toBeNull();
    act(() => useAgentStore.setState({ projectId: 'alpha' }));
    expect(await screen.findByText('作者点名 · 本机 · book-test')).toBeTruthy();
    expect(screen.getByText('未收到有效意见')).toBeTruthy();
    expect(screen.getByRole('heading').parentElement?.textContent).not.toContain('已完成');
    expect(screen.queryByText(/另一位成员/)).toBeNull();
  });

  it('剧情图审查分段读取结束后再展示建议，保留作者的追问和回答', async () => {
    const target = { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'follow' };
    const text = JSON.stringify({ issues: [{
      node_id: 'n2', severity: 'low', message: '渡口太安静了。', suggestion: '补一句船夫的吆喝。',
    }] });
    const review = makeChild({
      child_run_id: 'child_plot_review_previous', instruction: '只返回 JSON',
      result: { findings: text.slice(0, 32), sources: [], truncated: true },
    });
    const follow = makeChild({
      child_run_id: target.childRunId, continued_from_child_run_id: review.child_run_id,
      material_refs: ['review-findings:' + review.child_run_id],
      author_followup: true, instruction: '怎么加？',
      result: { findings: '让船夫**喊一声**。', sources: [], truncated: false },
    });
    fetchTranscriptMock.mockImplementation(async (_p, _s, _t, id) => ({
      child_run_id: id, complete: true, entry_count: 0, steps: [], child: id === 'follow' ? follow : review,
    }));
    const meta = { sha256: 'abc', char_length: text.length };
    readResultMock.mockResolvedValueOnce({ ...meta, text: text.slice(0, 40), next_offset: 40, complete: false })
      .mockResolvedValueOnce({ ...meta, text: text.slice(40), next_offset: null, complete: true });
    useChildInspectorStore.getState().openChild(target, [review, follow]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    fireEvent.click(await screen.findByRole('button', { name: '读取全文' }));
    const more = await screen.findByRole('button', { name: '继续读取' });
    expect(screen.getByRole('list', { name: '协作助手对话记录' }).textContent).not.toMatch(/JSON|issues|node_id|请读取全文/);
    fireEvent.click(more);
    expect(await screen.findByText(/补一句船夫的吆喝/)).toBeTruthy();
    expect(screen.getByText('怎么加？')).toBeTruthy();
    expect(screen.getByText('喊一声').tagName).toBe('STRONG');
  });

  it('剧情图审查对话只展示纯文字，保留追问入口', async () => {
    const target = { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'child_plot_review_notes' };
    const findings = JSON.stringify({ issues: [{
      node_id: 'n1', severity: 'medium', message: '她何时看过[那封信](https://example.org)？',
      suggestion: '让她在上船前拆信。', patch: { action: '内部替换文本' },
    }] });
    const review = makeChild({
      child_run_id: target.childRunId, instruction: '按审查要求只返回 JSON',
      result: { findings, sources: [], truncated: false },
    });
    fetchTranscriptMock.mockResolvedValue({ child_run_id: target.childRunId, complete: true, entry_count: 2, steps: [
      { kind: 'task', index: 0, summary: review.instruction },
      { kind: 'assistant', index: 1, summary: findings.slice(0, 32) },
    ] });
    useChildInspectorStore.getState().openChild(target, [review]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByRole('textbox', { name: '追问协作助手' })).toBeTruthy();
    const panel = screen.getByRole('list', { name: '协作助手对话记录' });
    expect(panel.textContent).not.toMatch(/JSON|node_id|issues|内部替换文本/);
    expect(panel.textContent).toContain('她何时看过[那封信](https://example.org)？\n让她在上船前拆信。');
    expect(panel.querySelector('a')).toBeNull();
    expect(screen.queryByTestId('execution-process-group')).toBeNull();
  });

  it('每次追问的思考只出现在对应的回答上方，普通回答不重复显示', async () => {
    const first = makeChild();
    const second = makeChild({ child_run_id: 'follow', instruction: '再核对一次', author_followup: true,
      continued_from_child_run_id: first.child_run_id, result: { findings: '第二轮结论', sources: [], truncated: false } });
    fetchTranscriptMock.mockImplementation(async (_p, _s, _t, id) => ({
      child_run_id: id, complete: true, entry_count: 2, steps: [
        { kind: 'thinking', index: 0, summary: id === 'follow' ? '复核交班' : '初看交班' },
        { kind: 'assistant', index: 1, summary: id === 'follow' ? '第二轮结论' : first.result!.findings },
      ],
    }));
    useChildInspectorStore.getState().openChild(
      { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'follow' }, [first, second]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    await waitFor(() => expect(screen.getAllByRole('button', { name: /思考过程/ })).toHaveLength(2));
    const [earlier, later] = screen.getAllByTestId('turn-transcript');
    expect(earlier.textContent).toContain('初看交班');
    expect(earlier.textContent).not.toContain('复核交班');
    expect(later.textContent).toContain('复核交班');
    expect(later.textContent).not.toContain('初看交班');
    expect(later.textContent?.match(/第二轮结论/g)).toHaveLength(1);
  });

  it('allows questions about a published plot review while keeping incomplete reviews closed', async () => {
    const target = { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'child_plot_review_done' };
    const review = makeChild({ child_run_id: target.childRunId });
    fetchTranscriptMock.mockResolvedValue({ child_run_id: target.childRunId, complete: true, entry_count: 0, steps: [] });
    useChildInspectorStore.getState().openChild(target, [review]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByRole('textbox', { name: '追问协作助手' })).toBeTruthy();
    expect(screen.getByText('仅解释原审查结论')).toBeTruthy();
    act(() => useChildInspectorStore.getState().openChild(target, [{ ...review, completion: 'partial' }]));
    expect(screen.queryByRole('textbox', { name: '追问协作助手' })).toBeNull();
  });

  it('renders header, status, budget, and trace steps including normal/redacted thinking, paired tool call, steering, and assistant', async () => {
    seedSession('s1', {
      t1: {
        childRuns: [
          makeChild({
            child_run_id: 'child-1',
            model_tier: 'fast',
            subagent_type: 'timeline_reader',
            execution_mode: 'background',
            target_scope: '第1-3章',
          }),
        ],
      },
    });
    useChildInspectorStore.getState().openChild({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child-1',
    });

    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);

    const inspector = screen.getByTestId('child-run-inspector');
    expect(inspector.getAttribute('role')).toBe('complementary');
    expect(inspector.textContent).toContain('时间线核查');
    expect(screen.getByRole('heading', { name: '时间线核查' }).title).toContain('timeline_reader');
    expect(inspector.textContent).toContain('已完成');
    expect(inspector.textContent).toContain('3/8 次请求');
    expect(inspector.textContent).toContain('快速');
    expect(inspector.textContent).toContain('后台');
    expect(inspector.textContent).toContain('第1-3章');

    await waitFor(() =>
      expect(fetchTranscriptMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'),
    );

    expect(screen.queryByRole('tab')).toBeNull();
    const process = await screen.findByRole('button', { name: /执行过程 · 1 次工具操作/ });
    expect(process.getAttribute('aria-expanded')).toBe('false');
    const turn = screen.getByTestId('turn-transcript');
    expect(turn.querySelector('[data-testid="execution-process-group"]')).toBeTruthy();
    expect(turn.lastElementChild?.textContent).toContain('时间线在第二天早晨出现冲突。');
    fireEvent.click(process);
    expect(process.getAttribute('aria-expanded')).toBe('true');
    expect(turn.textContent).toContain('先检查守塔人的交接日期');
    expect(turn.textContent).toContain('服务商隐藏');
    const tool = screen.getByRole('button', { name: /get_story_fact/ });
    expect(tool.textContent).toContain('完成');
    fireEvent.click(tool);
    const detail = screen.getByTestId('tool-call-detail-call-1');
    expect(detail.textContent).toContain('交接日期为五月三日早晨。');
    expect(detail.textContent).toContain('artifact-fact-2');

    expect(inspector.textContent).toContain('主助手的补充说明');
    expect(inspector.textContent).toContain('请额外确认第二章末尾的钟声时间。');
    expect(inspector.textContent).toContain('已确认五月三日早晨存在一处时间偏差。');
  });

  it('switches siblings inside the inspector and jumps to predecessor via 续跑 chip', async () => {
    seedSession('s1', {
      t0: {
        childRuns: [
          makeChild({
            child_run_id: 'child-0',
            role: '前序人物核查',
          }),
        ],
      },
      t1: {
        childRuns: [
          makeChild({
            child_run_id: 'child-1',
            role: '时间线核查',
            continued_from_child_run_id: 'child-0',
          }),
          makeChild({
            child_run_id: 'child-2',
            role: '伏笔核查',
            status: 'running',
            result: null,
          }),
        ],
      },
    });
    useChildInspectorStore.getState().openChild({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child-1',
    });

    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);

    const sibling2 = screen.getByRole('button', { name: /伏笔核查/ });
    fireEvent.click(sibling2);
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('child-2');

    const sibling1 = screen.getByRole('button', { name: /时间线核查/ });
    fireEvent.click(sibling1);
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('child-1');

    const continuedChip = screen.getByRole('button', { name: /接续/ });
    fireEvent.click(continuedChip);
    expect(useChildInspectorStore.getState().selected).toEqual({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't0',
      childRunId: 'child-0',
    });
  });

  it('同名助手按原调用次序区分，追问仍显示首轮的角色和邀请来源', async () => {
    const original = makeChild();
    const follow = makeChild({
      child_run_id: 'follow', author_followup: true, continued_from_child_run_id: original.child_run_id,
      role: '', status: 'running', result: null,
    });
    seedSession('s1', { t1: {
      childRuns: [original, makeChild({ child_run_id: 'second' }), follow],
      context: { creative_team_result: { status: 'complete', members: [
        { child_run_id: original.child_run_id, role: original.role, status: 'succeeded', reason: '作者点名' },
      ] } },
    } });
    useAgentStore.setState({ projectId: 'alpha' });
    useChildInspectorStore.getState().openChild({ ...selected, childRunId: follow.child_run_id });
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByRole('heading', { name: '时间线核查 1' })).toBeTruthy();
    expect(screen.getByText('运行中')).toBeTruthy();
    expect(screen.getByText('作者点名')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '时间线核查 2' }));
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('second');
    expect(screen.queryByText('作者点名')).toBeNull();
  });

  it('在同一轮下方展开来源与核查，并读取长回答', async () => {
    seedSession('s1', {
      t1: {
        childRuns: [
          makeChild({
            result: {
              findings: '前半段结论。',
              sources: ['entity-1'],
              truncated: true,
              result_chars: 3000,
              result_sha256: 'abc123def456',
            },
          }),
        ],
      },
    });
    useChildInspectorStore.getState().openChild({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child-1',
    });

    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByText('来源与核查'));
    expect(screen.getByText('前半段结论。')).toBeTruthy();
    expect(screen.getByText(/entity-1@rev-3/)).toBeTruthy();
    expect(screen.getByText(/第四章尚未核对/)).toBeTruthy();

    const read = screen.getByRole('button', { name: '读取全文' });
    expect(read.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText(/共 3000 字/)).toBeTruthy();
    fireEvent.click(read);
    await waitFor(() =>
      expect(readResultMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'),
    );
    expect(await screen.findByTestId('child-inspector-full-text')).toHaveProperty(
      'textContent',
      expect.stringContaining('完整核查结论'),
    );
    expect(screen.getByTestId('child-inspector-full-hash').textContent).toContain(
      'sha256:abc123def456',
    );
    expect(read.getAttribute('aria-expanded')).toBe('true');
    expect(document.getElementById(read.getAttribute('aria-controls')!)).toBe(screen.getByTestId('child-inspector-full-text'));
    fireEvent.click(screen.getByRole('button', { name: '收起全文' }));
    expect(read.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText('前半段结论。')).toBeTruthy();
  });

  it('部分完成的任务不标成绿色成功', async () => {
    useChildInspectorStore.getState().openChild(selected, [makeChild({ status: 'succeeded', completion: 'partial' })]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    const status = await screen.findByText('部分完成');
    expect(status.classList.contains('text-orange')).toBe(true);
  });

  it('区分完成度、停止原因、模型报错和已释放的预留额度', async () => {
    useChildInspectorStore.getState().openChild(selected, [makeChild({
      status: 'failed', completion: 'none', stop_reason: 'provider_failure', error_code: 'provider_timeout',
      budget: null, budget_used: 1, budget_reserved: 0, result: null,
    })]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByText(/模型服务响应超时/)).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toBe('没有结论 · 模型服务未完成响应');
    expect(screen.getByTestId('child-run-budget').textContent).toBe('1 次请求');
    expect(screen.queryByText(/请求次数用完|provider_timeout/)).toBeNull();
  });

  it('来源区能区分原任务选段和实际读到的章节，不显示内部调用编号', async () => {
    useChildInspectorStore.getState().openChild(selected, [makeChild({
      checked: [
        { kind: 'material', ref: 'creative:agent_turn_test', name: '原任务的编辑器选段' },
        { kind: 'tool_result', tool: 'read_chapter', name: '第三章 归处无名' },
      ],
    })]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    fireEvent.click(await screen.findByText('来源与核查'));
    const evidence = screen.getByText(/已核对的依据/).textContent;
    expect(evidence).toContain('原任务的编辑器选段、第三章 归处无名');
    expect(evidence).not.toContain('creative:');
  });

  it('保留受限预算、缺项、已核对的依据和部分结论', async () => {
    useChildInspectorStore.getState().openChild(selected, [makeChild({
      status: 'failed', completion: 'partial', stop_reason: 'child_request_budget_exhausted',
      budget: { ...makeChild().budget!, granted: 3, remaining: 0, limited_by_cap: true },
    })]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByText('部分完成')).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toBe('部分结论 · 请求次数用完');
    const budget = screen.getByTestId('child-run-budget');
    expect(budget.textContent).toBe('3/3 次请求 · 按上限');
    expect(budget.title).toContain('已用 3 / 获批 3 次请求（申请 8，按上限批准）');
    fireEvent.click(screen.getByText('来源与核查'));
    expect(screen.getByTestId('child-run-unverified').textContent).toContain('第四章尚未核对');
    expect(screen.getByText(/已核对的依据/).textContent).toContain('fact-2');
  });

  it('待澄清时在对应对话显示问题和选项并可补充说明', async () => {
    useChildInspectorStore.getState().openChild(selected, [makeChild({
      status: 'failed', completion: 'blocked', stop_reason: 'child_needs_parent_input', result: null,
      clarification: { question: '你想核对哪一章？', options: ['第一章', '第二章'] },
    })]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByText('你想核对哪一章？')).toBeTruthy();
    expect(screen.getByText('第一章')).toBeTruthy();
    expect(screen.getByText('第二章')).toBeTruthy();
    expect(screen.getByPlaceholderText('补充说明…')).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toContain('等待澄清');
  });

  it('取消本轮多个子任务时失败可重试，成功后刷新父会话', async () => {
    const cancelAll = vi.mocked(cancelTurnChildRuns);
    cancelAll.mockResolvedValueOnce({ kind: 'failed', detail: '取消未生效' }).mockResolvedValueOnce({ cancelled: 2 });
    const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession');
    useChildInspectorStore.getState().openChild(selected, [
      makeChild({ status: 'running', result: null }),
      makeChild({ child_run_id: 'child-2', status: 'planned', result: null }),
    ]);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    const button = screen.getByRole('button', { name: '取消全部子任务' });
    fireEvent.click(button);
    expect((await screen.findByRole('alert')).textContent).toContain('取消未生效');
    expect(refresh).not.toHaveBeenCalled();
    fireEvent.click(button);
    await waitFor(() => expect(refresh).toHaveBeenCalledWith('alpha', 's1'));
    expect(cancelAll).toHaveBeenCalledWith('alpha', 's1', 't1');
    expect(cancelAll).toHaveBeenCalledTimes(2);
    expect(cancelMock).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).toBeNull();
    refresh.mockRestore();
  });

  it('cancels an active child run and closes on Escape or close button', async () => {
    seedSession('s1', {
      t1: {
        childRuns: [
          makeChild({
            status: 'running',
            result: null,
            progress: {
              charged: 2,
              granted: 8,
              current_tool: 'get_story_rules',
            },
          }),
        ],
      },
    });
    useChildInspectorStore.getState().openChild({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child-1',
    });

    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);

    expect(screen.getByText('正在读取创作规则')).toBeTruthy();
    expect(screen.getByTestId('child-run-budget').textContent).toBe('2/8 次请求');
    expect(screen.queryByRole('button', { name: '取消全部子任务' })).toBeNull();
    const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession');
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() => expect(refresh).toHaveBeenCalledWith('alpha', 's1'));
    expect(cancelMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1');
    refresh.mockRestore();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(useChildInspectorStore.getState().selected).toBeNull();

    act(() => {
      useChildInspectorStore.getState().openChild({
        projectId: 'alpha',
        sessionId: 's1',
        turnId: 't1',
        childRunId: 'child-1',
      });
    });
    fireEvent.click(screen.getByRole('button', { name: '收起协作助手详情' }));
    expect(useChildInspectorStore.getState().selected).toBeNull();
  });
});

const selected = { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'child-1' };
const sendMock = vi.mocked(sendChildMessage);

describe('子代理对话', () => {
  beforeEach(() => {
    sendMock.mockReset();
    useChildInspectorStore.setState({ drafts: {} });
  });

  it('默认显示任务和结论，在同一栏追问，保留上下文并同步独立完成的回答', async () => {
    seedSession('s1', { t1: { childRuns: [makeChild()] } });
    useChildInspectorStore.getState().openChild(selected);
    const next = makeChild({
      child_run_id: 'follow', continued_from_child_run_id: 'child-1',
      instruction: '怎么改？', status: 'planned', result: null, author_followup: true,
    });
    sendMock.mockResolvedValue({ child: next });
    fetchTranscriptMock.mockImplementation(async (_p, _s, _t, id) => ({
      child_run_id: id, complete: true, entry_count: 0, steps: [],
      child: id === 'follow'
        ? { ...next, status: 'succeeded', result: { findings: '把钟声提前一天。', sources: [], truncated: false } }
        : makeChild(),
    }));
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(screen.queryByRole('tab')).toBeNull();
    expect(screen.getByTestId('child-composer').classList.contains('composer-pill-ring')).toBe(true);
    expect(screen.getByText('核对第一章到第三章时间线').classList.contains('bg-accent-tint/85')).toBe(true);
    expect(screen.getByText('核对第一章到第三章时间线')).toBeTruthy();
    expect(screen.getByText('时间线在第二天早晨出现冲突。')).toBeTruthy();
    const box = screen.getByRole('textbox', { name: '追问协作助手' });
    fireEvent.change(box, { target: { value: '  怎么改？  ' } });
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true });
    expect(sendMock).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(sendMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1', '怎么改？', expect.any(String)));
    expect(await screen.findByText('把钟声提前一天。')).toBeTruthy();
    expect(screen.getByText('怎么改？')).toBeTruthy();
    expect(screen.getAllByTestId('turn-transcript')).toHaveLength(2);
    expect(screen.queryByTestId('execution-process-group')).toBeNull();
    expect(screen.getByText('时间线在第二天早晨出现冲突。')).toBeTruthy();
    expect(screen.getByRole('textbox')).toHaveProperty('value', '');
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('follow');
  });

  it('额度用尽的部分结论可以追问，网络结果未知保留草稿并使用同一个请求标识重试', async () => {
    seedSession('s1', { t1: { childRuns: [makeChild({
      status: 'failed', completion: 'partial', stop_reason: 'child_request_budget_exhausted',
    })] } });
    useChildInspectorStore.getState().openChild(selected);
    sendMock.mockResolvedValue({ kind: 'failed', detail: '发送结果未知' });
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/请求次数用完/)).toBeTruthy();
    const box = screen.getByRole('textbox');
    fireEvent.change(box, { target: { value: '请继续核对第四章' } });
    fireEvent.click(screen.getByRole('button', { name: /发送/ }));
    expect(await screen.findByText('发送结果未知')).toBeTruthy();
    expect(box).toHaveProperty('value', '请继续核对第四章');
    fireEvent.click(screen.getByRole('button', { name: /发送/ }));
    expect(sendMock).toHaveBeenCalledTimes(2);
    expect(sendMock.mock.calls[1]).toEqual(sendMock.mock.calls[0]);
  });

  it('切换子代理不串草稿，晚到的消息不会强行切换当前对话', async () => {
    seedSession('s1', { t1: { childRuns: [makeChild(), makeChild({
      child_run_id: 'b', role: '伏笔核查', status: 'running', result: null,
    })] } });
    useChildInspectorStore.getState().openChild(selected);
    let done!: (result: Awaited<ReturnType<typeof sendChildMessage>>) => void;
    sendMock.mockReturnValue(new Promise((resolve) => { done = resolve; }));
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '继续查' } });
    fireEvent.click(screen.getByRole('button', { name: /发送/ }));
    fireEvent.click(screen.getByRole('button', { name: /伏笔核查/ }));
    const other = screen.getByRole('textbox');
    expect(other).toHaveProperty('value', '');
    fireEvent.change(other, { target: { value: '等待时先写好' } });
    expect(screen.getByRole('button', { name: /发送/ })).toHaveProperty('disabled', true);
    await act(async () => done({ child: makeChild({ child_run_id: 'follow', continued_from_child_run_id: 'child-1' }) }));
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('b');
    expect(screen.getByRole('textbox')).toHaveProperty('value', '等待时先写好');
    fireEvent.click(screen.getByRole('button', { name: /时间线核查/ }));
    fireEvent.click(screen.getByRole('button', { name: /伏笔核查/ }));
    expect(screen.getByRole('textbox')).toHaveProperty('value', '等待时先写好');
  });

  it.each(['cancelled', 'outcome_unknown'])('%s 保留记录但禁止续跑', async (status) => {
    seedSession('s1', { t1: { childRuns: [makeChild({ status, result: null })] } });
    useChildInspectorStore.getState().openChild(selected);
    render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
    expect(await screen.findByText(/无法继续追问/)).toBeTruthy();
    expect(screen.queryByRole('textbox')).toBeNull();
  });
});

it('从协作快照打开对话，长回答可读全文，不依赖当前时间线分页', async () => {
  const initial = makeChild({ result: { findings: '长回答预览', sources: [], truncated: true } });
  useChildInspectorStore.getState().openChild(selected, [initial]);
  render(<ChildRunInspector projectId="alpha" sessionId="s1" />);
  expect(screen.getByText('长回答预览')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '读取全文' }));
  expect(await screen.findByText(/完整核查结论/)).toBeTruthy();
  expect(screen.queryByText('长回答预览')).toBeNull();
});
