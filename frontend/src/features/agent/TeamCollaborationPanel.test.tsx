import { useState } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const agentApi = vi.hoisted(() => ({
  fetchTeamCollaboration: vi.fn(),
  updateTeamCollaboration: vi.fn(),
  cancelChildRun: vi.fn(),
  cancelTurnChildRuns: vi.fn(),
}));

vi.mock('../../services/agent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/agent')>();
  return {
    ...actual,
    fetchTeamCollaboration: agentApi.fetchTeamCollaboration,
    updateTeamCollaboration: agentApi.updateTeamCollaboration,
    cancelChildRun: agentApi.cancelChildRun,
    cancelTurnChildRuns: agentApi.cancelTurnChildRuns,
  };
});

import { TeamCollaborationPanel } from './TeamCollaborationPanel';
import { useAgentStore } from '../../state/agent';
import { useChildInspectorStore } from '../../state/childInspector';
import type { TeamCollaborationSnapshot } from '../../services/agent';

function makeSnapshot(overrides: Partial<TeamCollaborationSnapshot> = {}): TeamCollaborationSnapshot {
  return {
    session_id: 's1',
    enabled: false,
    source: 'none',
    licensed: true,
    policy: {
      max_children_per_parent: 4,
      max_concurrency: 2,
      default_child_budget: 8,
      root_request_limit: 64,
    },
    active_turn_id: 't1',
    budget: {
      root_limit: 64,
      root_used: 4,
      root_remaining: 60,
      child_reserved: 0,
      child_used: 0,
    },
    counts: {
      total: 0,
      active: 0,
      planned: 0,
      running: 0,
      succeeded: 0,
      failed: 0,
      cancelled: 0,
      outcome_unknown: 0,
    },
    child_runs: [],
    ...overrides,
  };
}

describe('TeamCollaborationPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAgentStore.getState().reset();
    useChildInspectorStore.getState().closeChild();
    agentApi.fetchTeamCollaboration.mockReset().mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot(),
    });
    agentApi.updateTeamCollaboration.mockReset().mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({ enabled: true, source: 'author' }),
    });
    agentApi.cancelChildRun.mockReset().mockResolvedValue({ child: null, changed: true });
    agentApi.cancelTurnChildRuns.mockReset().mockResolvedValue({ kind: 'ok', cancelled: 1 });
  });

  it('shows compact standby dialog by default and lets the author toggle collaboration on', async () => {
    const onSnapshot = vi.fn();
    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
        onSnapshot={onSnapshot}
      />,
    );

    const dialog = await screen.findByRole('dialog', { name: '智能体团队协作' });
    expect(dialog.getAttribute('data-testid')).toBe('team-collaboration-panel');
    expect((await screen.findByTestId('team-collaboration-badge')).textContent).toBe('按需');
    expect(screen.getByText('对话中智能体也可按需开启子代理协作')).toBeTruthy();
    expect(screen.getByTestId('team-collab-concurrency').textContent).toBe('0/2');
    expect(screen.getByTestId('team-collab-quota').textContent).toBe('0/4');
    const budget = screen.getByTestId('team-collab-budget');
    expect(budget.textContent).toBe('4/64');
    expect(budget.getAttribute('title')).toBe('子代理预留 0 · 实耗 0');
    expect(screen.queryByTestId('team-collab-child-list')).toBeNull();
    expect(screen.queryByRole('button', { name: '收起' })).toBeNull();

    const toggle = screen.getByRole('switch', { name: '开启主动团队协作' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(agentApi.updateTeamCollaboration).toHaveBeenCalledWith('alpha', 's1', true);
    });
    await waitFor(() => {
      expect(screen.getByTestId('team-collaboration-badge').textContent).toBe('已开启');
    });
    expect(onSnapshot).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: true, source: 'author' }),
    );
  });

  it('closes when Escape is pressed inside the dialog', async () => {
    const onClose = vi.fn();
    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={onClose}
      />,
    );

    const dialog = await screen.findByRole('dialog', { name: '智能体团队协作' });
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('shows agent self-activation badge and active child run cancellation', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        budget: {
          root_limit: 32,
          root_used: 8,
          root_remaining: 18,
          child_reserved: 6,
          child_used: 2,
        },
        counts: {
          total: 1,
          active: 1,
          planned: 0,
          running: 1,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_1',
            status: 'running',
            profile: 'readonly-analysis',
            instruction: '核查第一章人物动机与伏笔',
            tools: ['read_chapter'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 6,
            budget_used: 2,
            budget: {
              unit: 'model_requests',
              requested: 6,
              granted: 6,
              charged: 2,
              remaining: 4,
              limited_by_cap: false,
              finalization_used: false,
            },
            result: { findings: '', sources: [], truncated: false },
            result_version: {},
            error_code: '',
            created_at: '2026-12-28T00:00:00Z',
            updated_at: '2026-12-28T00:00:00Z',
          },
        ],
      }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect((await screen.findByTestId('team-collaboration-badge')).textContent).toBe('运行中 1');
    expect(screen.getByTestId('team-collab-child-list')).toBeTruthy();
    expect(screen.getByText('核查第一章人物动机与伏笔')).toBeTruthy();
    expect(screen.getByTestId('team-collab-budget').getAttribute('title')).toBe('子代理预留 6 · 实耗 2');

    fireEvent.click(screen.getByRole('button', { name: /取消子代理：核查第一章人物动机/ }));
    await waitFor(() => {
      expect(agentApi.cancelChildRun).toHaveBeenCalledWith('alpha', 's1', 't1', 'child_1');
    });

    fireEvent.click(screen.getByRole('button', { name: '全部取消' }));
    await waitFor(() => {
      expect(agentApi.cancelTurnChildRuns).toHaveBeenCalledWith('alpha', 's1', 't1');
    });
  });

  it('shows agent self-activated label when enabled by agent with no active runs', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
      }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect((await screen.findByTestId('team-collaboration-badge')).textContent).toBe('自启');
  });

  it('silently refreshes when child run status changes without showing loading text', async () => {
    let resolveRefresh: ((value: { kind: 'ok'; collaboration: TeamCollaborationSnapshot }) => void) | null = null;
    agentApi.fetchTeamCollaboration
      .mockResolvedValueOnce({ kind: 'ok', collaboration: makeSnapshot() })
      .mockImplementationOnce(() => new Promise((resolve) => { resolveRefresh = resolve; }));

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect((await screen.findByTestId('team-collaboration-badge')).textContent).toBe('按需');

    act(() => {
      useAgentStore.getState().setStreamStatus('s1', 'live');
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 1,
        type: 'run_started',
        turn_id: 't1',
        payload: {},
      });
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
                    child_run_id: 'child_1',
                    status: 'running',
                    profile: 'readonly-analysis',
                    instruction: '后台分析',
                    tools: [],
                    material_refs: [],
                    budget_unit: 'model_requests',
                    budget_reserved: 4,
                    budget_used: 1,
                    result: null,
                  }],
                },
              },
            },
          },
        },
      }));
    });

    await waitFor(() => {
      expect(agentApi.fetchTeamCollaboration).toHaveBeenCalledTimes(2);
    });
    expect(screen.queryByText('正在读取…')).toBeNull();
    expect(screen.getByTestId('team-collab-concurrency').textContent).toBe('0/2');

    await act(async () => {
      resolveRefresh?.({
        kind: 'ok',
        collaboration: makeSnapshot({
          enabled: true,
          source: 'agent',
          counts: {
            total: 1,
            active: 1,
            planned: 0,
            running: 1,
            succeeded: 0,
            failed: 0,
            cancelled: 0,
            outcome_unknown: 0,
          },
        }),
      });
    });
    expect(await screen.findByTestId('team-collaboration-badge')).toHaveProperty('textContent', '运行中 1');
  });

  it('shows subtle draft badge for staged-collaboration child runs', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        active_turn_id: 't1',
        counts: {
          total: 1,
          active: 1,
          planned: 0,
          running: 1,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_staged_1',
            status: 'running',
            profile: 'staged-collaboration',
            instruction: '起草第二章开篇片段',
            tools: ['stage_chapter_draft_segment'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 4,
            budget_used: 1,
            budget: {
              unit: 'model_requests',
              requested: 4,
              granted: 4,
              charged: 1,
              remaining: 3,
              limited_by_cap: false,
              finalization_used: false,
            },
            result: { findings: '', sources: [], truncated: false },
            result_version: {},
            error_code: '',
            created_at: '2026-12-28T00:00:00Z',
            updated_at: '2026-12-28T00:00:00Z',
          },
        ],
      }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByText('起草第二章开篇片段')).toBeTruthy();
    expect(screen.getByText('草案')).toBeTruthy();
  });

  it('disables toggle and displays capability notice when unlicensed', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({ licensed: false }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByTestId('capability-locked-agent.child_runs')).toBeTruthy();
    expect((screen.getByRole('switch', { name: '开启主动团队协作' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows calm usage count without progress bar under loose fuse root_limit and amber dot for partial_with_evidence', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        policy: {
          max_children_per_parent: 12,
          max_concurrency: 6,
          default_child_budget: 48,
          root_request_limit: 1000,
        },
        budget: {
          root_limit: 1000,
          root_used: 18,
          root_remaining: 982,
          child_reserved: 0,
          child_used: 16,
        },
        counts: {
          total: 1,
          active: 0,
          planned: 0,
          running: 0,
          succeeded: 0,
          failed: 1,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_partial_1',
            status: 'failed',
            delivery_state: 'partial_with_evidence',
            completion: 'partial',
            profile: 'readonly-analysis',
            instruction: '核查前十章伏笔',
            tools: ['read_chapter'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 16,
            budget_used: 16,
            budget: {
              unit: 'model_requests',
              requested: 16,
              granted: 16,
              charged: 16,
              remaining: 0,
              limited_by_cap: false,
              finalization_used: true,
            },
            result: { findings: '已核查前八章。', sources: [], truncated: false },
            result_version: {},
            error_code: 'child_partial_budget_exhausted',
            created_at: '2026-12-28T00:00:00Z',
            updated_at: '2026-12-28T00:00:00Z',
          },
        ],
      }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect((await screen.findByTestId('team-collab-budget')).textContent).toBe('已用 18 次');
    expect(screen.queryByRole('progressbar')).toBeNull();
    const row = screen.getByText('核查前十章伏笔').closest('li');
    expect(row).toBeTruthy();
    expect(row?.getAttribute('title')).toBe('部分完成');
    expect(row?.querySelector('.bg-orange')).toBeTruthy();
    expect(row?.querySelector('.bg-red')).toBeNull();
  });

  it('does not refetch in a loop when parent passes a fresh inline onSnapshot that calls setState', async () => {
    function ParentHarness() {
      const [headerState, setHeaderState] = useState<{
        sessionId: string;
        enabled: boolean;
        source: 'none' | 'author' | 'agent';
        activeCount: number;
      } | null>(null);
      return (
        <div>
          <span data-testid="parent-active">{headerState?.activeCount ?? -1}</span>
          <TeamCollaborationPanel
            projectId="alpha"
            sessionId="s1"
            onClose={vi.fn()}
            onSnapshot={(snap) =>
              setHeaderState({
                sessionId: snap.session_id,
                enabled: snap.enabled,
                source: snap.source,
                activeCount: snap.counts.active,
              })
            }
          />
        </div>
      );
    }

    render(<ParentHarness />);
    await screen.findByRole('dialog', { name: '智能体团队协作' });
    await waitFor(() => {
      expect(screen.getByTestId('parent-active').textContent).toBe('0');
    });
    // Flush any queued effect ticks to prove no refetch loop starts.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 40));
    });
    expect(agentApi.fetchTeamCollaboration).toHaveBeenCalledTimes(1);
  });

  it('merges live stream progress and metadata into popover rows without triggering extra HTTP refetches on progress ticks', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        active_turn_id: 't1',
        counts: {
          total: 1,
          active: 1,
          planned: 0,
          running: 1,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_live_1',
            status: 'running',
            profile: 'readonly-analysis',
            instruction: '核查前三章人物线',
            tools: ['get_story_rules'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 24,
            budget_used: 1,
            budget: {
              unit: 'model_requests',
              requested: 24,
              granted: 24,
              charged: 1,
              remaining: 23,
              limited_by_cap: false,
              finalization_used: false,
            },
            result: null,
          },
        ],
      }),
    });

    // Seed stream state with the same running child before render.
    useAgentStore.getState().setStreamStatus('s1', 'live');
    useAgentStore.setState({
      streams: {
        s1: {
          sessionId: 's1',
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
            order: ['t1'],
            turns: {
              t1: {
                turnId: 't1',
                outcome: 'running',
                prompt: '核查',
                assistantText: '',
                answerFinal: false,
                firstSequence: 1,
                errorCode: null,
                errorMessage: null,
                waiting: null,
                attemptCount: 1,
                attempts: [],
                usage: null,
                canRegenerate: false,
                capabilityStatuses: {},
                childRuns: [{
                  child_run_id: 'child_live_1',
                  status: 'running',
                  profile: 'readonly-analysis',
                  instruction: '核查前三章人物线',
                  tools: ['get_story_rules'],
                  material_refs: [],
                  budget_unit: 'model_requests',
                  budget_reserved: 24,
                  budget_used: 1,
                  result: null,
                }],
              },
            },
          },
        },
      },
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByText('核查前三章人物线')).toBeTruthy();
    expect(agentApi.fetchTeamCollaboration).toHaveBeenCalledTimes(1);

    // Send live ephemeral progress ticks: must update popover UI without refetching HTTP snapshot.
    act(() => {
      useAgentStore.getState().ingestEvent('s1', {
        sequence: 0,
        type: 'child_progress',
        turn_id: 't1',
        status: 'running',
        payload: {
          child_run_id: 'child_live_1',
          status: 'running',
          role: '伏笔员',
          model_tier: 'fast',
          continued_from_child_run_id: 'child_0',
          charged: 5,
          granted: 24,
          current_tool: 'get_story_rules',
          activity: '正在调用工具 get_story_rules',
        },
      });
    });

    expect(await screen.findByTestId('team-collab-child-progress')).toHaveProperty('textContent', '正在读取创作规则');
    expect(screen.getByText('5/24')).toBeTruthy();
    expect(screen.getByTestId('team-collab-child-role').textContent).toBe('伏笔员');
    expect(screen.getByTestId('team-collab-child-model-tier').textContent).toBe('快速');
    expect(screen.getByTestId('team-collab-child-continued').textContent).toBe('续跑');

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 40));
    });
    expect(agentApi.fetchTeamCollaboration).toHaveBeenCalledTimes(1);
  });

  it('merges execution_mode from live stream state and shows a compact 后台 tag for background children', async () => {
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        active_turn_id: 't1',
        counts: {
          total: 1,
          active: 1,
          planned: 0,
          running: 1,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_bg_panel',
            status: 'running',
            profile: 'readonly-analysis',
            instruction: '后台核查全书时间线',
            tools: ['get_story_time_model'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 16,
            budget_used: 1,
            result: null,
          },
        ],
      }),
    });

    useAgentStore.getState().setStreamStatus('s1', 'live');
    useAgentStore.setState({
      streams: {
        s1: {
          sessionId: 's1',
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
            order: ['t1'],
            turns: {
              t1: {
                turnId: 't1',
                outcome: 'running',
                prompt: '核查',
                assistantText: '',
                answerFinal: false,
                firstSequence: 1,
                errorCode: null,
                errorMessage: null,
                waiting: null,
                attemptCount: 1,
                attempts: [],
                usage: null,
                canRegenerate: false,
                capabilityStatuses: {},
                childRuns: [{
                  child_run_id: 'child_bg_panel',
                  status: 'running',
                  profile: 'readonly-analysis',
                  instruction: '后台核查全书时间线',
                  execution_mode: 'background',
                  tools: ['get_story_time_model'],
                  material_refs: [],
                  budget_unit: 'model_requests',
                  budget_reserved: 16,
                  budget_used: 1,
                  result: null,
                }],
              },
            },
          },
        },
      },
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByText('后台核查全书时间线')).toBeTruthy();
    const tag = screen.getByTestId('team-collab-child-background');
    expect(tag.textContent).toBe('后台');
    expect(tag.getAttribute('title')).toBe('后台异步运行，完成后自动唤醒主对话');
  });

  it('opens the selected child run in the right-side inspector and closes the popover', async () => {
    const onClose = vi.fn();
    agentApi.fetchTeamCollaboration.mockResolvedValue({
      kind: 'ok',
      collaboration: makeSnapshot({
        enabled: true,
        source: 'agent',
        active_turn_id: 't1',
        counts: {
          total: 1,
          active: 0,
          planned: 0,
          running: 0,
          succeeded: 1,
          failed: 0,
          cancelled: 0,
          outcome_unknown: 0,
        },
        child_runs: [
          {
            child_run_id: 'child_inspect_1',
            status: 'succeeded',
            profile: 'readonly-analysis',
            instruction: '检查伏笔回收情况',
            tools: ['get_story_fact'],
            material_refs: [],
            budget_unit: 'model_requests',
            budget_reserved: 8,
            budget_used: 2,
            result: { findings: '全部回收', sources: [], truncated: false },
            result_version: {},
            error_code: '',
            created_at: '2026-12-28T00:00:00Z',
            updated_at: '2026-12-28T00:00:00Z',
          },
        ],
      }),
    });

    render(
      <TeamCollaborationPanel
        projectId="alpha"
        sessionId="s1"
        onClose={onClose}
      />,
    );

    const rowText = await screen.findByText('检查伏笔回收情况');
    fireEvent.click(rowText);
    expect(useChildInspectorStore.getState().selected).toEqual({
      projectId: 'alpha',
      sessionId: 's1',
      turnId: 't1',
      childRunId: 'child_inspect_1',
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
