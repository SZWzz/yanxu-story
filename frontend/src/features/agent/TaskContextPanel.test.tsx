import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const agentApi = vi.hoisted(() => ({
  fetchAgentTasks: vi.fn(),
  fetchAgentTaskBatches: vi.fn(),
  createAgentTaskBatch: vi.fn(),
  pauseAgentTaskBatch: vi.fn(),
  resumeAgentTaskBatch: vi.fn(),
  createAgentTask: vi.fn(),
  linkAgentTaskSession: vi.fn(),
  fetchAgentTaskSummaries: vi.fn(),
  fetchAgentTaskDecisions: vi.fn(),
  createAgentTaskSummary: vi.fn(),
  reviseAgentTaskSummary: vi.fn(),
  acceptAgentTaskSummary: vi.fn(),
  reviseAgentTaskDecision: vi.fn(),
  acceptAgentTaskDecision: vi.fn(),
}));

vi.mock('../../services/agent', () => agentApi);
vi.mock('../../services/documents', () => ({
  readDocument: vi.fn(async (_projectId: string, documentId: string) => ({
    kind: 'ok', path: `${documentId}.md`, content: '', fingerprint: `fp-${documentId}`, truncated: false,
  })),
}));

import { TaskContextPanel } from './TaskContextPanel';
import { useAgentStore } from '../../state/agent';
import { useTreeStore } from '../../state/tree';
import { readDocument } from '../../services/documents';

const documents = ['doc-1', 'doc-2', 'doc-3'].map((documentId, index) => ({
  kind: 'document' as const,
  id: `document:${documentId}`,
  path: `章节/第${index + 1}章.md`,
  name: `第${index + 1}章.md`,
  documentId,
  modified: 'now',
  size: 10,
  type: 'note',
  tags: [],
}));

const task = {
  task_id: 'task-1',
  project_id: 'alpha',
  title: '追踪悬念',
  status: 'planned',
  control_version: 1,
  items: [{
    item_id: 'item-1', target_kind: 'document', target_id: 'doc-1', base_version: 'fp-doc-1',
    label: '第一章', ordinal: 0, status: 'pending', version: 1,
  }],
  sessions: [],
  created_at: '2026-09-30',
  updated_at: '2026-09-30',
};

beforeEach(() => {
  vi.clearAllMocks();
  agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [] });
  agentApi.fetchAgentTaskBatches.mockResolvedValue({ kind: 'ok', batches: [] });
  agentApi.createAgentTaskBatch.mockResolvedValue({ kind: 'ok', batch: {} });
  agentApi.pauseAgentTaskBatch.mockResolvedValue({ kind: 'ok', batch: {} });
  agentApi.resumeAgentTaskBatch.mockResolvedValue({ kind: 'ok', batch: {} });
  agentApi.createAgentTask.mockResolvedValue({ kind: 'ok', task });
  agentApi.linkAgentTaskSession.mockResolvedValue({
    kind: 'ok', link: { link_id: 'link-1', task_id: 'task-1', item_id: null, session_id: 's1', relation: 'continuation', created_at: '' },
  });
  agentApi.fetchAgentTaskSummaries.mockResolvedValue({ kind: 'ok', summaries: [] });
  agentApi.fetchAgentTaskDecisions.mockResolvedValue({ kind: 'ok', decisions: [] });
  agentApi.createAgentTaskSummary.mockResolvedValue({
    kind: 'ok', summary: { summary_id: 'summary-1', version: 1, status: 'pending_review', content_text: '待审摘要' },
  });
  useTreeStore.setState({
    status: 'ready',
    projectId: 'alpha',
    tree: { root: documents, orphaned: [] },
  });
});

describe('TaskContextPanel', () => {
  it('creates a durable batch from selected task targets without starting the model', async () => {
    const plannedBatch = {
      batch_id: 'batch-new', project_id: 'alpha', task_id: 'task-1', request_id: 'request-1',
      status: 'planned', control_version: 1,
      items: [{ batch_item_id: 'bi-1', item_id: 'item-1', ordinal: 0, status: 'pending', turn_id: null, attempt_id: null, run_id: null }],
      progress: { completed: 0, total: 1, counts: { pending: 1 } }, created_at: '', updated_at: '',
    };
    agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [task] });
    agentApi.createAgentTaskBatch.mockResolvedValue({ kind: 'ok', batch: plannedBatch });
    render(<TaskContextPanel projectId="alpha" sessionId={null} />);

    const includeFirstItem = await screen.findByRole('checkbox', { name: '加入批次：第一章' });
    if (!(includeFirstItem as HTMLInputElement).checked) fireEvent.click(includeFirstItem);
    fireEvent.click(await screen.findByRole('button', { name: '创建批次' }));
    await waitFor(() => expect(agentApi.createAgentTaskBatch).toHaveBeenCalledWith(
      'alpha', 'task-1', { requestId: expect.any(String), itemIds: ['item-1'] },
    ));
    expect(await screen.findByText('待开始 · 0/1')).toBeTruthy();
  });

  it('restores a paused batch from the server and resumes it with the current control version', async () => {
    const pausedBatch = {
      batch_id: 'batch-1', project_id: 'alpha', task_id: 'task-1', request_id: 'batch-request',
      status: 'paused', control_version: 4,
      items: [
        { batch_item_id: 'bi-1', item_id: 'item-1', ordinal: 0, status: 'succeeded', turn_id: 't1', attempt_id: 'a1', run_id: 'r1' },
        { batch_item_id: 'bi-2', item_id: 'item-2', ordinal: 1, status: 'pending', turn_id: null, attempt_id: null, run_id: null },
      ],
      progress: { completed: 1, total: 2, counts: { succeeded: 1, pending: 1 } },
      created_at: '', updated_at: '',
    };
    const resumedBatch = { ...pausedBatch, status: 'queued', control_version: 5 };
    agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [{ ...task, sessions: [
      { link_id: 'link-1', task_id: 'task-1', item_id: null, session_id: 's1', relation: 'continuation', created_at: '' },
    ], items: [
      task.items[0], { ...task.items[0], item_id: 'item-2', target_id: 'doc-2', ordinal: 1, label: '第二章' },
    ] }] });
    agentApi.fetchAgentTaskBatches.mockResolvedValue({ kind: 'ok', batches: [pausedBatch] });
    agentApi.resumeAgentTaskBatch.mockResolvedValue({ kind: 'ok', batch: resumedBatch });
    render(<TaskContextPanel projectId="alpha" sessionId="s1" />);

    expect(await screen.findByText('已暂停 · 1/2')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '继续批次' }));
    await waitFor(() => expect(agentApi.resumeAgentTaskBatch).toHaveBeenCalledWith(
      'alpha', 'task-1', 'batch-1', { requestId: expect.any(String), expectedControlVersion: 4 },
    ));
    expect(await screen.findByText('排队中 · 1/2')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: /选择此项到输入区/ }));
    expect(useAgentStore.getState().taskBinding).toMatchObject({
      taskId: 'task-1', batchId: 'batch-1', itemId: 'item-2', label: '第二章',
    });
  });

  it('shows attempt-level batch totals and keeps unpriced cost unknown', async () => {
    const batch = {
      batch_id: 'batch-usage', project_id: 'alpha', task_id: 'task-1', request_id: 'usage-request',
      status: 'partially_failed', control_version: 2,
      items: [{
        batch_item_id: 'bi-usage', item_id: 'item-1', ordinal: 0, status: 'succeeded',
        turn_id: 'turn-1', attempt_id: 'attempt-2', run_id: 'run-2',
        attempts: [
          { id: 'attempt-1', turn_id: 'turn-1', run_id: 'run-1', attempt_no: 1, trigger: 'submit', status: 'failed', retry_of_attempt_id: null, usage: { requests: 1 } },
          { id: 'attempt-2', turn_id: 'turn-1', run_id: 'run-2', attempt_no: 2, trigger: 'retry', status: 'succeeded', retry_of_attempt_id: 'attempt-1', usage: { requests: 1 } },
        ],
        usage: { state: 'partial', attempts: 2, reported_attempts: 2, requests: 2, tool_calls: 1, input_tokens: 30, output_tokens: 10, total_tokens: 40, cost: null, price_version: null },
      }],
      usage: { state: 'partial', attempts: 2, reported_attempts: 2, requests: 2, tool_calls: 1, input_tokens: 30, output_tokens: 10, total_tokens: 40, cost: null, price_version: null },
      progress: { completed: 1, total: 1, counts: { succeeded: 1 } },
      created_at: '', updated_at: '',
    };
    agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [task] });
    agentApi.fetchAgentTaskBatches.mockResolvedValue({ kind: 'ok', batches: [batch] });
    render(<TaskContextPanel projectId="alpha" sessionId={null} />);

    const usage = await screen.findByTestId('task-batch-usage');
    expect(usage.textContent).toContain('模型请求 2 次');
    expect(usage.textContent).toContain('输入 30 · 输出 10 · 合计 40 tokens');
    expect(usage.textContent).toContain('费用未知');
    expect(screen.getByRole('progressbar', { name: '执行批次进度' }).getAttribute('aria-valuetext')).toBe('1/1 项已完成');
    expect(screen.getByText('第 1 次 失败；第 2 次 已完成')).toBeTruthy();
  });

  it('creates a task with three stable document targets and links the current session', async () => {
    render(<TaskContextPanel projectId="alpha" sessionId="s1" />);

    fireEvent.click(screen.getByRole('button', { name: '新建多目标任务' }));
    fireEvent.change(screen.getByRole('textbox', { name: '多目标任务名称' }), { target: { value: '追踪悬念' } });
    for (const name of ['第1章.md', '第2章.md', '第3章.md']) {
      fireEvent.click(screen.getByRole('checkbox', { name: new RegExp(name.replace('.', '\\.')) }));
    }
    fireEvent.click(screen.getByRole('button', { name: '创建任务' }));

    await waitFor(() => expect(agentApi.createAgentTask).toHaveBeenCalledTimes(1));
    expect(agentApi.createAgentTask).toHaveBeenCalledWith('alpha', expect.objectContaining({
      title: '追踪悬念',
      items: [
        { targetKind: 'document', targetId: 'doc-1', baseVersion: 'fp-doc-1', label: '第1章.md' },
        { targetKind: 'document', targetId: 'doc-2', baseVersion: 'fp-doc-2', label: '第2章.md' },
        { targetKind: 'document', targetId: 'doc-3', baseVersion: 'fp-doc-3', label: '第3章.md' },
      ],
    }));
    expect(agentApi.linkAgentTaskSession).toHaveBeenCalledWith('alpha', 'task-1', expect.objectContaining({
      sessionId: 's1', relation: 'continuation',
    }));
  });

  it('lets the author search for targets beyond the first displayed page', async () => {
    const manyDocuments = Array.from({ length: 40 }, (_, index) => ({
      ...documents[0],
      id: `document:book-${index + 1}`,
      path: `manuscript/book-${index + 1}.md`,
      name: `book-${index + 1}.md`,
      documentId: `book-${index + 1}`,
    }));
    useTreeStore.setState({ tree: { root: manyDocuments, orphaned: [] } });
    render(<TaskContextPanel projectId="alpha" sessionId={null} />);

    fireEvent.click(screen.getByRole('button', { name: '新建多目标任务' }));
    fireEvent.change(screen.getByRole('searchbox', { name: '搜索文稿目标' }), {
      target: { value: 'book-40' },
    });

    expect(screen.getByRole('checkbox', { name: /book-40\.md/ })).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: /book-1\.md/ })).toBeNull();
  });

  it('lets the author add a manual summary that remains pending review', async () => {
    agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [task] });
    render(<TaskContextPanel projectId="alpha" sessionId="s1" />);

    await screen.findByRole('option', { name: '追踪悬念' });
    fireEvent.change(screen.getByRole('textbox', { name: '任务摘要' }), {
      target: { value: '第一章留下的信件要在第三章回收。' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存待审摘要' }));

    await waitFor(() => expect(agentApi.createAgentTaskSummary).toHaveBeenCalledWith(
      'alpha',
      'task-1',
      expect.objectContaining({ contentText: '第一章留下的信件要在第三章回收。' }),
    ));
  });

  it('reuses the same create request id when the first network outcome is unknown', async () => {
    agentApi.createAgentTask
      .mockResolvedValueOnce({ kind: 'unknown', detail: 'network' })
      .mockResolvedValueOnce({ kind: 'ok', task });
    render(<TaskContextPanel projectId="alpha" sessionId={null} />);

    fireEvent.click(screen.getByRole('button', { name: '新建多目标任务' }));
    fireEvent.change(screen.getByRole('textbox', { name: '多目标任务名称' }), { target: { value: '追踪悬念' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /第1章\.md/ }));
    fireEvent.click(screen.getByRole('button', { name: '创建任务' }));
    await screen.findByText(/结果未确认/);
    fireEvent.click(screen.getByRole('button', { name: '重试创建任务' }));

    await waitFor(() => expect(agentApi.createAgentTask).toHaveBeenCalledTimes(2));
    const firstRequest = agentApi.createAgentTask.mock.calls[0][1];
    const retryRequest = agentApi.createAgentTask.mock.calls[1][1];
    expect(retryRequest.requestId).toBe(firstRequest.requestId);
    expect(readDocument).toHaveBeenCalledTimes(1);
  });

  it('requires an explicit author action to accept a pending summary as a decision', async () => {
    const pendingSummary = {
      summary_id: 'summary-1', task_id: 'task-1', item_id: null, revision: 1,
      status: 'pending_review', content_text: '第一章留下的信件要在第三章回收。',
      source_turn_id: null, source_artifact_id: null, source_version: null, stale_reason: '', version: 2,
    };
    const acceptedSummary = { ...pendingSummary, status: 'accepted' };
    let currentSummaries = [pendingSummary];
    let currentDecisions: Array<Record<string, unknown>> = [];
    agentApi.fetchAgentTasks.mockResolvedValue({ kind: 'ok', tasks: [task] });
    agentApi.fetchAgentTaskSummaries.mockImplementation(async () => ({ kind: 'ok', summaries: currentSummaries }));
    agentApi.fetchAgentTaskDecisions.mockImplementation(async () => ({ kind: 'ok', decisions: currentDecisions }));
    agentApi.acceptAgentTaskSummary.mockImplementation(async () => {
      currentSummaries = [acceptedSummary];
      currentDecisions = [{
        decision_id: 'decision-1', task_id: 'task-1', revision: 1, status: 'accepted',
        content_text: pendingSummary.content_text, source_summary_id: 'summary-1', version: 1,
      }];
      return { kind: 'ok', summary: acceptedSummary, decision: currentDecisions[0] };
    });
    render(<TaskContextPanel projectId="alpha" sessionId="s1" />);

    await screen.findByText(pendingSummary.content_text);
    fireEvent.click(screen.getByRole('button', { name: '接受为决定' }));

    await waitFor(() => expect(agentApi.acceptAgentTaskSummary).toHaveBeenCalledWith(
      'alpha', 'task-1', 'summary-1', { requestId: expect.any(String), expectedVersion: 2 },
    ));
    expect(await screen.findByText('摘要已接受，并生成作者决定。')).toBeTruthy();
    expect(screen.getByText('作者决定')).toBeTruthy();
    await waitFor(() => expect(screen.getAllByText(pendingSummary.content_text, { selector: 'p' })).toHaveLength(2));
  });
});
