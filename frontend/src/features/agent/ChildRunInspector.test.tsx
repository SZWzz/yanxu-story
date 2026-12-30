import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  cancelChildRun,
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
  turns: Record<string, { childRuns: AgentChildRunView[]; turnId?: string }>,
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
  it('renders header, status, budget, and trace steps including normal/redacted thinking, paired tool call, steering, and assistant', async () => {
    seedSession('s1', {
      t1: {
        childRuns: [
          makeChild({
            child_run_id: 'child-1',
            model_tier: 'fast',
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
    expect(inspector.textContent).toContain('已完成');
    expect(inspector.textContent).toContain('3/8 步');
    expect(inspector.textContent).toContain('快速');
    expect(inspector.textContent).toContain('后台');
    expect(inspector.textContent).toContain('第1-3章');

    await waitFor(() =>
      expect(fetchTranscriptMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'),
    );

    expect(await screen.findByText(/思考 2 段/)).toBeTruthy();
    expect(screen.getByText(/工具 1 次/)).toBeTruthy();

    const thinkingCards = screen.getAllByTestId('child-trace-thinking');
    expect(thinkingCards).toHaveLength(2);
    expect(thinkingCards[0].textContent).toContain('推理思考');
    expect(thinkingCards[0].textContent).toContain('先检查守塔人的交接日期');
    expect(thinkingCards[1].textContent).toContain('加密思考');

    const toolCards = screen.getAllByTestId('child-trace-tool');
    expect(toolCards).toHaveLength(1);
    expect(toolCards[0].textContent).toContain('完成');
    fireEvent.click(toolCards[0].querySelector('button')!);
    expect(toolCards[0].textContent).toContain('交接日期为五月三日早晨。');
    expect(toolCards[0].textContent).toContain('artifact-fact-2');

    expect(inspector.textContent).toContain('父代理补充指令');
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

    const continuedChip = screen.getByRole('button', { name: /续跑/ });
    fireEvent.click(continuedChip);
    expect(useChildInspectorStore.getState().selected).toEqual({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't0',
      childRunId: 'child-0',
    });
  });

  it('switches to 结论与来源 tab and reads truncated full text with sha256 digest', async () => {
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

    fireEvent.click(screen.getByTestId('child-inspector-tab-result'));
    expect(screen.getByText('前半段结论。')).toBeTruthy();
    expect(screen.getByText(/entity-1@rev-3/)).toBeTruthy();
    expect(screen.getByText(/第四章尚未核对/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '读取全文' }));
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
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() =>
      expect(cancelMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'),
    );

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
    fireEvent.click(screen.getByRole('button', { name: '收起子代理详情' }));
    expect(useChildInspectorStore.getState().selected).toBeNull();
  });
});
