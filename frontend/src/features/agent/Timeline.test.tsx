import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { Timeline } from './Timeline';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore, type ArtifactsState } from '../../state/artifacts';
import type { AgentArtifactRow } from '../../services/agent';
import { resolveInteraction, retryTurn } from '../../services/agent';
import { emptyProjection, type AgentEventPayload } from '../../domain/agentStream';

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
  streamAgentEvents: vi.fn(),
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

describe('Timeline', () => {
  it('says there is no turn yet instead of an empty answer', () => {
    seed([]);
    render(<Timeline projectId="alpha" sessionId="s1" />);
    expect(screen.getByText(/这个任务还没有回合/)).toBeTruthy();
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
    expect(detail.textContent).toContain('write_document');
    expect(detail.textContent).toContain('章节/第八章.md');
    expect(detail.textContent).toContain('1 项');

    fireEvent.click(screen.getByRole('button', { name: '批准' }));
    expect(resolveInteraction).toHaveBeenCalledWith('alpha', {
      sessionId: 's1',
      turnId: 't1',
      decision: 'approve',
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
