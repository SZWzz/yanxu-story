import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import {
  cancelChildRun,
  cancelTurnChildRuns,
  fetchChildTranscript,
  readChildResult,
} from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import {
  CHILD_WAIT_NOTE,
  ChildRuns,
  childCompletionLabel,
  childRunErrorLabel,
  childRunIsActive,
  childRunStatusLabel,
  childStopReasonLabel,
  isBlockedNeedsInput,
  waitingHeading,
} from './ChildRuns';
import { useChildInspectorStore } from '../../state/childInspector';

vi.mock('../../services/agent', () => ({
  cancelTurnChildRuns: vi.fn(),
  cancelChildRun: vi.fn(),
  readChildResult: vi.fn(),
  fetchChildTranscript: vi.fn(),
}));

const cancelMock = vi.mocked(cancelTurnChildRuns);
const cancelOneMock = vi.mocked(cancelChildRun);
const readResultMock = vi.mocked(readChildResult);
const fetchTranscriptMock = vi.mocked(fetchChildTranscript);

function child(overrides: Partial<AgentChildRunView> = {}): AgentChildRunView {
  return {
    child_run_id: 'child-1',
    status: 'succeeded',
    profile: 'readonly-analysis',
    instruction: '整理这两条资料的冲突点',
    tools: ['get_material_detail'],
    material_refs: ['entity-1'],
    budget_unit: 'model_requests',
    budget_reserved: 2,
    budget_used: 1,
    result: {
      findings: '两条资料的冲突在时间线。',
      sources: ['entity-1'],
      truncated: false,
    },
    result_version: { 'entity-1': 'rev-3' },
    ...overrides,
  };
}

beforeEach(() => {
  cancelMock.mockReset();
  cancelOneMock.mockReset();
  readResultMock.mockReset();
  fetchTranscriptMock.mockReset();
  useChildInspectorStore.getState().closeChild();
});

describe('<ChildRuns />', () => {
  it('renders nothing when the turn has no children', () => {
    const { container } = render(
      <ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[]} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('keeps the block collapsed until the author opens it, then shows status result and budget', () => {
    render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[child()]} />);

    const toggle = screen.getByRole('button', { name: /子代理任务/ });
    expect(toggle.textContent).toContain('1 个');
    expect(screen.queryByText('整理这两条资料的冲突点')).toBeNull();

    fireEvent.click(toggle);
    expect(screen.getByText('整理这两条资料的冲突点')).toBeTruthy();
    expect(screen.getByText('已完成')).toBeTruthy();
    expect(screen.getByText(/结论|两条资料的冲突在时间线。/)).toBeTruthy();
    expect(screen.getByText('来源：entity-1')).toBeTruthy();
    expect(screen.getByText('版本：entity-1@rev-3')).toBeTruthy();
    expect(screen.getByTestId('child-run-budget').textContent).toBe('1 步');
    expect(screen.getByTestId('child-run-budget').getAttribute('title')).toBe('已用 1 次请求');
    // 终态的孩子不给取消按钮：那会是一个点了也不会发生的事。
    expect(screen.queryByRole('button', { name: '取消全部子任务' })).toBeNull();
  });

  it('cancels a single active child without showing a duplicate cancel-all button', async () => {
    cancelOneMock.mockResolvedValue({ child: null, changed: true });
    const onChanged = vi.fn();
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ status: 'running', result: null, result_version: {} })]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByText('运行中')).toBeTruthy();
    // 运行中不显示“完成度未知”噪音，单活跃任务不重复显示“取消全部子任务”。
    expect(screen.queryByTestId('child-run-completion')).toBeNull();
    expect(screen.queryByRole('button', { name: '取消全部子任务' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /取消这一个子代理任务/ }));

    await waitFor(() => expect(cancelOneMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'));
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  });

  it('cancels all active children when multiple children are running and surfaces failure', async () => {
    cancelMock.mockResolvedValueOnce({ cancelled: 2 });
    const onChanged = vi.fn();
    const { rerender } = render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({ child_run_id: 'child-1', status: 'running', result: null }),
          child({ child_run_id: 'child-2', status: 'planned', result: null }),
        ]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    fireEvent.click(screen.getByRole('button', { name: '取消全部子任务' }));

    await waitFor(() => expect(cancelMock).toHaveBeenCalledWith('alpha', 's1', 't1'));
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));

    cancelMock.mockResolvedValueOnce({ kind: 'failed', detail: '取消失败：服务端拒绝了这一笔。' });
    rerender(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({ child_run_id: 'child-1', status: 'running', result: null }),
          child({ child_run_id: 'child-2', status: 'planned', result: null }),
        ]}
        onChanged={onChanged}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '取消全部子任务' }));
    await waitFor(() => expect(screen.getByText('取消失败：服务端拒绝了这一笔。')).toBeTruthy());
  });

  it('cancels exactly one child without touching the others', async () => {
    cancelOneMock.mockResolvedValue({ child: null, changed: true });
    const onChanged = vi.fn();
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({ child_run_id: 'child-a', status: 'running', result: null, result_version: {} }),
          child({ child_run_id: 'child-b', status: 'running', result: null, result_version: {} }),
        ]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    const oneButtons = screen.getAllByRole('button', { name: /取消这一个子代理任务/ });
    expect(oneButtons).toHaveLength(2);
    fireEvent.click(oneButtons[0]);

    await waitFor(() =>
      expect(cancelOneMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-a'),
    );
    expect(cancelOneMock).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  });

  it('reads a long result in full on demand and shows the content digest', async () => {
    readResultMock.mockResolvedValue({
      text: '完整结论：' + '守塔人的日志逐日记录了灯座的磨损。'.repeat(20),
      complete: true,
      next_offset: null,
      sha256: 'deadbeef',
      char_length: 9000,
    });
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            result: {
              findings: '前半段结论',
              sources: ['entity-1'],
              truncated: true,
              result_ref: 'sha256:deadbeef',
              result_sha256: 'deadbeef',
              result_chars: 9000,
            },
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByText(/已显示前/)).toBeTruthy();
    const readFull = screen.getByRole('button', { name: '读取全文' });
    expect(readFull.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(readFull);

    await waitFor(() => expect(readResultMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'));
    await waitFor(() => expect(screen.getByTestId('child-run-full-text').textContent).toContain('完整结论'));
    expect(screen.getByTestId('child-run-full-hash').textContent).toContain('sha256:deadbeef');

    // 点击「收起全文」只在本地收起，不再重复请求服务端。
    const collapse = screen.getByRole('button', { name: '收起全文' });
    expect(collapse.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(collapse);
    expect(screen.queryByTestId('child-run-full-text')).toBeNull();
    expect(readResultMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: '读取全文' }).getAttribute('aria-expanded')).toBe('false');
  });

  it('tells the author what a failure means instead of printing the internal code', () => {
    expect(childRunErrorLabel('child_scope_unprovable')).toContain('范围无法核验');
    expect(childRunErrorLabel('parent_cancelled')).toContain('被取消');
    // P1-b：失联重跑被判「额度用尽」时，作者看到的是额度这件事，不是内部码。
    expect(childRunErrorLabel('child-budget-exhausted')).toContain('额度');
    expect(childRunErrorLabel('weird_internal_code')).not.toContain('weird_internal_code');
  });

  it('labels the states the server can report, and only planned/running are cancellable', () => {
    expect(childRunStatusLabel('planned')).toBe('排队中');
    expect(childRunStatusLabel('running')).toBe('运行中');
    expect(childRunStatusLabel('outcome_unknown')).toBe('结果未知');
    expect(childRunStatusLabel('something-new')).toBe('状态未知');
    expect(childRunIsActive('planned')).toBe(true);
    expect(childRunIsActive('running')).toBe(true);
    for (const status of ['succeeded', 'failed', 'cancelled', 'outcome_unknown']) {
      expect(childRunIsActive(status)).toBe(false);
    }
  });
});

describe('挂起卡片的措辞', () => {
  it('separates a waiting child from an author question or an approval', () => {
    expect(waitingHeading('child_wait', 'delegate_readonly_analysis')).toBe('等待子代理任务');
    expect(waitingHeading('child_wait', 'delegate_staged_task')).toBe('等待子代理任务');
    expect(waitingHeading('question', 'ask_user_question')).toBe('等待作者回答');
    expect(waitingHeading('question', 'some_tool')).toBe('等待作者回答');
    expect(waitingHeading('approval', 'write_chapter')).toBe('等待批准的操作');
    expect(CHILD_WAIT_NOTE).toContain('子代理任务');
  });
});

it('shows the recorded provider rejection and used requests after a failed reservation is released', () => {
  render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[
    child({ status: 'failed', budget_reserved: 0, budget_used: 1, error_code: 'provider_bad_request' }),
  ]} />);
  fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
  expect(screen.getByText(/模型服务拒绝了请求/)).toBeTruthy();
  expect(screen.getByTestId('child-run-budget').textContent).toBe('1 步');
  expect(screen.queryByText(/1 \/ 0/)).toBeNull();
  expect(screen.queryByText(/原因未记录/)).toBeNull();
});

describe('RB04：完成度、预算与缺项（与执行终态分开显示）', () => {
  function opened(overrides: Partial<AgentChildRunView> = {}) {
    render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[child(overrides)]} />);
    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
  }

  it('shows requested / granted / charged apart, including a strategy cap', () => {
    opened({
      status: 'succeeded',
      budget_used: 4,
      budget_reserved: 0,
      budget: {
        unit: 'model_requests',
        requested: 8,
        granted: 4,
        charged: 4,
        remaining: 0,
        limited_by_cap: true,
        finalization_used: true,
      },
    });
    expect(screen.getByTestId('child-run-budget').textContent).toContain('4/4 步');
    expect(screen.getByTestId('child-run-budget').textContent).toContain('按上限');
    expect(screen.getByTestId('child-run-budget').getAttribute('title')).toContain('已用 4 / 获批 4 次请求');
    expect(screen.getByTestId('child-run-budget').getAttribute('title')).toContain('申请 8，按上限批准');
  });

  it('shows a partial result with its gaps and stop reason, and never calls it complete', () => {
    opened({
      status: 'failed',
      error_code: 'usage_limit_exceeded',
      completion: 'partial',
      stop_reason: 'child_request_budget_exhausted',
      unverified: ['人物来源未读：ent-2', '额度内最后一次请求已用于收尾；未覆盖的部分未核'],
      checked: [{ kind: 'tool_result', tool: 'get_story_rules', call_id: 'c1' }],
      budget: {
        unit: 'model_requests',
        requested: 3,
        granted: 3,
        charged: 3,
        remaining: 0,
        limited_by_cap: false,
        finalization_used: true,
      },
      result: { findings: '部分结论：世界规则里写十三岁入铺。', sources: [], truncated: false },
    });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('部分结论');
    expect(screen.getByTestId('child-run-completion').textContent).toContain('请求次数用完');
    expect(screen.getByTestId('child-run-unverified').textContent).toContain('人物来源未读：ent-2');
    expect(screen.getByTestId('child-run-checked').textContent).toContain('get_story_rules');
    // 触限不许被说成服务商冷却或“等一会儿”。
    expect(screen.queryByText(/冷却|限频|稍后再试|等一会儿/)).toBeNull();
  });

  it('reads an old record without a completion field as unknown, not as complete', () => {
    opened({ status: 'succeeded', completion: undefined, result: { findings: '旧记录的结论', sources: [], truncated: false } });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('完成度未知');
  });

  it('shows no conclusion at all as none, and a cancelled child as cancelled', () => {
    opened({
      status: 'cancelled',
      completion: 'none',
      stop_reason: 'parent_cancelled',
      result: { findings: '', sources: [], truncated: false },
    });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('没有结论');
    expect(screen.getByTestId('child-run-completion').textContent).toContain('所属任务被取消');
    expect(screen.queryByText(/冷却|限频/)).toBeNull();
  });

  it('renders a subtle draft badge for staged-collaboration children', () => {
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ profile: 'staged-collaboration', instruction: '起草开篇片段' })]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByText('起草开篇片段')).toBeTruthy();
    expect(screen.getByText('草案')).toBeTruthy();
  });

  it('keeps a provider failure distinguishable from a budget stop', () => {
    opened({
      status: 'failed',
      completion: 'none',
      stop_reason: 'provider_failure',
      error_code: 'provider_timeout',
      result: { findings: '', sources: [], truncated: false },
    });
    expect(screen.getByText(/模型服务响应超时/)).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toContain('模型服务未完成响应');
    expect(screen.getByTestId('child-run-completion').textContent).not.toContain('请求次数用完');
  });

  it('renders a partial truncated child result calmly in amber as 部分完成 instead of red 失败', () => {
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'failed',
            error_code: 'output_incomplete',
            completion: 'partial',
            stop_reason: 'child_output_truncated',
            unverified: ['输出触达单次长度上限被截断，末尾可能不完整'],
            result: { findings: '已保留的8000字部分结论。', sources: ['entity-1'], truncated: false },
          }),
        ]}
      />,
    );
    const toggle = screen.getByRole('button', { name: /子代理任务/ });
    expect(toggle.querySelector('.bg-orange')).toBeTruthy();
    expect(toggle.querySelector('.bg-red')).toBeNull();

    fireEvent.click(toggle);
    expect(screen.getByText('部分完成')).toBeTruthy();
    expect(screen.queryByText('失败')).toBeNull();
    expect(screen.getByText('已保留的8000字部分结论。')).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toContain('输出被截断');
    expect(screen.getByTestId('child-run-unverified').textContent).toContain('输出触达单次长度上限被截断');
    expect(childRunErrorLabel('output_incomplete')).toContain('已保留已产出的部分结论');
    const item = screen.getByTestId('child-run');
    expect(item.querySelector('.bg-orange')).toBeTruthy();
    expect(item.querySelector('.bg-red')).toBeNull();
  });

  it('renders friendly labels and amber warning state for partial_with_evidence delivery_state and budget codes', () => {
    expect(childRunErrorLabel('child_partial_budget_exhausted')).toContain('部分结论');
    expect(childRunErrorLabel('child_partial_output_truncated')).toContain('部分结论');
    expect(childRunErrorLabel('child_partial_completion')).toContain('部分结论');
    expect(childRunErrorLabel('child_request_budget_exhausted')).toContain('请求次数');

    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'failed',
            delivery_state: 'partial_with_evidence',
            error_code: 'child_partial_budget_exhausted',
            completion: 'partial',
            stop_reason: 'child_request_budget_exhausted',
            result: { findings: '已核对前三章核心设定。', sources: ['entity-1'], truncated: false },
          }),
        ]}
      />,
    );
    const toggle = screen.getByRole('button', { name: /子代理任务/ });
    expect(toggle.querySelector('.bg-orange')).toBeTruthy();
    expect(toggle.querySelector('.bg-red')).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByText('部分完成')).toBeTruthy();
    expect(screen.queryByText('失败')).toBeNull();
    expect(screen.getByText(/已达到这次子代理任务的请求次数上限/)).toBeTruthy();
  });
});

describe('子代理实时进度与元信息展示', () => {
  it('renders live progress with human-readable tool label, live step count, and metadata chips', () => {
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'running',
            role: '设定校对',
            model_tier: 'fast',
            continued_from_child_run_id: 'child-0',
            target_scope: '第1-3章',
            budget_used: 0,
            budget: {
              unit: 'model_requests',
              requested: 48,
              granted: 48,
              charged: 0,
              remaining: 48,
              limited_by_cap: false,
              finalization_used: false,
            },
            progress: {
              charged: 3,
              granted: 48,
              current_tool: 'get_story_rules',
              activity: '正在调用工具 get_story_rules',
            },
            result: null,
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByTestId('child-run-budget').textContent).toBe('3/48 步');
    expect(screen.getByTestId('child-run-role').textContent).toBe('设定校对');
    expect(screen.getByTestId('child-run-model-tier').textContent).toBe('快速');
    expect(screen.getByTestId('child-run-continued').textContent).toBe('续跑');
    expect(screen.getByTestId('child-run-continued').getAttribute('title')).toBe('续跑自 child-0');
    expect(screen.getByTestId('child-run-target-scope').textContent).toContain('第1-3章');
    expect(screen.getByTestId('child-run-progress').textContent).toBe('正在读取创作规则');
    expect(screen.getByTestId('child-run-progress').textContent).not.toContain('get_story_rules');
  });

  it('shows subagent_type in role tooltip when role is set and falls back when role is empty', () => {
    const { rerender } = render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            role: '设定校对',
            subagent_type: 'lore-auditor',
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByTestId('child-run-role').textContent).toBe('设定校对');
    expect(screen.getByTestId('child-run-role').getAttribute('title')).toBe('类型：lore-auditor');

    rerender(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            role: '',
            subagent_type: 'lore-auditor',
          }),
        ]}
      />,
    );
    expect(screen.getByTestId('child-run-role').textContent).toBe('lore-auditor');
    expect(screen.getByTestId('child-run-role').getAttribute('title')).toBeNull();
  });

  it('falls back to progress.activity when current_tool is absent and hides progress when terminal', () => {
    const { rerender } = render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'running',
            progress: {
              charged: 4,
              granted: 16,
              activity: '正在汇总结论',
            },
            result: null,
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.getByTestId('child-run-progress').textContent).toBe('正在汇总结论');

    rerender(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'succeeded',
            progress: {
              charged: 4,
              granted: 16,
              activity: '不应显示的旧进度',
            },
          }),
        ]}
      />,
    );
    expect(screen.queryByTestId('child-run-progress')).toBeNull();
  });

  it('renders a compact 后台 badge only when execution_mode is background', () => {
    const { rerender } = render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'running',
            execution_mode: 'background',
            result: null,
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    const badge = screen.getByTestId('child-run-background');
    expect(badge.textContent).toBe('后台');
    expect(badge.getAttribute('title')).toBe('后台异步运行，完成后自动唤醒主对话');

    rerender(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            status: 'running',
            execution_mode: 'sync',
            result: null,
          }),
        ]}
      />,
    );
    expect(screen.queryByTestId('child-run-background')).toBeNull();
  });
});

describe('子代理执行过程抽屉与澄清升级展示', () => {
  it('hides transcript toggle for planned children and lazily loads friendly steps on toggle', async () => {
    fetchTranscriptMock.mockResolvedValue({
      child_run_id: 'child-1',
      complete: false,
      entry_count: 8,
      steps: [
        { index: 0, kind: 'task', summary: '核对第三章时间线' },
        { index: 1, kind: 'tool_call', tool_name: 'get_story_fact', summary: '读取 fact-1' },
        { index: 2, kind: 'tool_result', tool_name: 'get_story_fact', is_error: true, summary: '权限不足，未读到正文' },
        { index: 3, kind: 'steering', summary: '补充：请优先核对第一章' },
        { index: 4, kind: 'assistant', summary: '已定位到一处日期偏差' },
      ],
    });

    const { rerender } = render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ status: 'planned', result: null })]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    expect(screen.queryByTestId('child-run-transcript-toggle')).toBeNull();

    rerender(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ status: 'succeeded' })]}
      />,
    );
    const toggle = screen.getByTestId('child-run-transcript-toggle');
    expect(toggle.textContent).toBe('查看过程');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('child-run-transcript')).toBeNull();

    fireEvent.click(toggle);
    await waitFor(() =>
      expect(fetchTranscriptMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'),
    );
    const drawer = await screen.findByTestId('child-run-transcript');
    expect(drawer.textContent).toContain('任务');
    expect(drawer.textContent).toContain('补充指令');
    expect(drawer.textContent).toContain('思考/答复');
    expect(drawer.textContent).toContain('权限不足，未读到正文');
    expect(drawer.textContent).toContain('已定位到一处日期偏差');
    expect(drawer.textContent).toContain('8');
    expect(toggle.textContent).toBe('收起过程');

    const errorRow = drawer.querySelector('[data-step-error="true"]');
    expect(errorRow).not.toBeNull();

    // Closing and reopening a terminal run reuses the cached transcript.
    fireEvent.click(toggle);
    expect(screen.queryByTestId('child-run-transcript')).toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByTestId('child-run-transcript')).toBeTruthy();
    expect(fetchTranscriptMock).toHaveBeenCalledTimes(1);
  });

  it('renders blocked clarification escalation in amber with question and options', () => {
    const blockedChild = child({
      status: 'failed',
      completion: 'blocked',
      delivery_state: 'blocked_needs_input',
      stop_reason: 'child_needs_parent_input',
      error_code: 'child_needs_parent_input',
      result: null,
      clarification: {
        question: '第三章的「林默」是指守塔人还是同名兄长？',
        options: ['守塔人林默', '同名兄长林默'],
      },
    });
    expect(isBlockedNeedsInput(blockedChild)).toBe(true);
    expect(childCompletionLabel('blocked')).toBe('待澄清');
    expect(childStopReasonLabel('child_needs_parent_input')).toBe('等待澄清');
    expect(childRunErrorLabel('child_needs_parent_input')).toBe(
      '子代理遇到需要确认的歧义，已暂停等待主代理或作者澄清。',
    );

    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[blockedChild]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    const item = screen.getByTestId('child-run');
    expect(item.textContent).toContain('待澄清');
    expect(item.querySelector('.bg-orange')).not.toBeNull();
    expect(screen.getByTestId('child-run-completion').textContent).toContain('等待澄清');
    expect(item.textContent).toContain('子代理遇到需要确认的歧义，已暂停等待主代理或作者澄清。');

    const callout = screen.getByTestId('child-run-clarification');
    expect(callout.textContent).toContain('第三章的「林默」是指守塔人还是同名兄长？');
    expect(callout.textContent).toContain('守塔人林默');
    expect(callout.textContent).toContain('同名兄长林默');
  });

  it('opens and toggles the right-side inspector store from the inspect button and card body', () => {
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ child_run_id: 'child-1', role: '时间线核查' })]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /子代理任务/ }));
    const inspectBtn = screen.getByTestId('child-run-inspect-button');
    expect(inspectBtn.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(inspectBtn);
    expect(useChildInspectorStore.getState().selected).toEqual({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child-1',
    });
    expect(inspectBtn.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(inspectBtn);
    expect(useChildInspectorStore.getState().selected).toBeNull();
    expect(inspectBtn.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(screen.getByText('整理这两条资料的冲突点'));
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('child-1');
  });
});
