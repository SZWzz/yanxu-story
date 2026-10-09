import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ChangeSet } from '@codemirror/state';

import { Composer } from './Composer';
import { useAgentStore } from '../../state/agent';
import { useDocumentsStore, type DocumentDraft } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { useSettingsStore, type ModelSettings } from '../../state/settings';
import { fetchLatestAgentContextCompression } from '../../services/agent';

vi.mock('../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../services/story')>('../../services/story');
  return {
    ...actual,
    fetchStoryPositions: vi.fn(async () => ({
      kind: 'ok',
      positions: [
        {
          id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: 'ch_1', ordinal: 1,
          calendar_label: '', revision_id: 'rev_pos_1', metadata: {}, created_at: '', updated_at: '',
        },
        {
          id: 'pos_20', project_id: 'alpha', label: '读者读到第20章', chapter_id: null, ordinal: 20,
          calendar_label: '', revision_id: 'rev_pos_20', metadata: {}, created_at: '', updated_at: '',
        },
      ],
    })),
  };
});

vi.mock('../../services/agent', async () => {
  const actual = await vi.importActual<typeof import('../../services/agent')>('../../services/agent');
  return {
    ...actual,
    fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
    fetchAgentContextSuggestions: vi.fn(async () => ({ kind: 'ok', items: [], hasMore: false })),
    fetchAgentSkills: vi.fn(async () => ({ kind: 'ok', items: [], hasMore: false })),
    fetchLatestAgentContextCompression: vi.fn(async () => ({ kind: 'not-found' })),
    createAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    fetchAgentContextCompression: vi.fn(async () => ({ kind: 'not-found' })),
    confirmAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    cancelAgentContextCompression: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    createSession: vi.fn(),
    previewAgentContext: vi.fn(async () => ({
      kind: 'ok',
      preview: {
        project_id: 'alpha', session_id: 's1', scene: 'chapter_generation', chapter_id: 'ch_1', scope: 'author',
        context_version: 2, work_scope: 'project', knowledge_mode: 'author',
        fingerprint: 'ctx-fp', preparation_id: 'agentprep-ctx', viewer_filter_applied: false,
        purpose_applied: 'author_view',
        manifest: [{
          source_id: 'event:evt_1', type: 'event', label: '门外人现身', path: '',
          excerpt: '发生状态：计划中，尚未发生', selected: true, omitted_reason: '', omitted_code: '',
          included_chars: 16,
        }, {
          source_id: 'entity:hidden', type: 'entity', label: '未披露身份', path: '人物/未披露身份.md',
          excerpt: '绝不能展示的来源正文', selected: false, omitted_reason: '角色视角不可见', omitted_code: 'viewer_filtered',
        }],
        coverage_gaps: [{ kind: 'scope_unannotated', detail: '存在未标认知资料' }],
        budget: { selected_count: 1, used_chars: 16, max_chars: 50000 },
        pins: { resolved: [], refused: [] },
      },
    })),
    sendMessage: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
    setAuthorizationMode: vi.fn(async (_p: string, _s: string, mode: string) => ({
      kind: 'ok',
      session: { authorization_mode: mode },
    })),
  };
});

const draft = (overrides: Partial<DocumentDraft> = {}): DocumentDraft => ({
  documentId: 'd1',
  path: '章节/第一章.md',
  content: '夜色压下来。',
  fingerprint: 'fp-1',
  draft: '夜色压下来。',
  baseContent: '夜色压下来。',
  baseFingerprint: 'fp-1',
  dirty: false,
  selection: null,
  scrollTop: 0,
  revision: 0,
  localChanges: ChangeSet.empty('夜色压下来。'.length),
  sentSnapshot: null,
  ...overrides,
});

const defaultRunImport = useTreeStore.getState().runImport;

beforeEach(() => {
  vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'not-found' });
  useAgentStore.getState().reset();
  useDocumentsStore.setState({ activeDocumentId: 'd1', openDocuments: [draft()] });
  useTreeStore.setState({ projectId: null, runImport: defaultRunImport });
});

const modeTrigger = () => screen.getByRole('button', { name: /^授权模式：/ });
const composerInput = () => screen.getByLabelText('创作要求') as HTMLTextAreaElement;

describe('composer task type', () => {
  it('submits ordinary conversation without preparing retrieval context', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(previewAgentContext).mockClear();
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '随便聊聊这个人物。');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.change(composerInput(), { target: { value: '随便聊聊这个人物。' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(previewAgentContext).not.toHaveBeenCalled();
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('context_preparation_id');
  });

  it('keeps the chapter task summary collapsed until the author opens it', () => {
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/本章任务详情');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.queryByRole('region', { name: '本章任务详情' })).toBeNull();
    fireEvent.click(screen.getByRole('option', { name: /本章任务详情/ }));
    expect(screen.getByRole('region', { name: '本章任务详情' })).toBeTruthy();
  });

  it('keeps the selected batch target visible beside the input until the author clears it', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    act(() => useAgentStore.getState().setTaskBinding({
      taskId: 'task-1', batchId: 'batch-1', itemId: 'item-1', label: '第一章',
    }));

    expect(screen.getByRole('status', { name: '批次执行目标' }).textContent).toContain('第一章');
    fireEvent.click(screen.getByRole('button', { name: '取消目标绑定' }));
    expect(screen.queryByRole('status', { name: '批次执行目标' })).toBeNull();
  });

  it('工作流通过 slash 菜单选择，四项都在且默认不显示额外说明', () => {
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.getByRole('option', { name: /普通回答/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /续写本章/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /局部重写/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /连续性检查/ })).toBeTruthy();
    // 选中工作流后才出现提示；候选描述只在作者打开命令菜单时出现。
    expect(screen.queryByTestId('workflow-hint')).toBeNull();
  });

  it('will not let a passage rewrite be chosen without a quoted range', () => {
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const rewrite = screen.getByRole('option', { name: /局部重写/ }) as HTMLButtonElement;
    expect(rewrite.disabled).toBe(true);
    fireEvent.click(rewrite);
    expect(useAgentStore.getState().workflow).toBe('');
    // 选不上的那一档不许自己跳：什么都没发生，就没有需要解释掉的东西。
    expect(screen.queryByRole('alert')).toBeNull();

    // 有了真实引用，同一项就能选，且解释按需要出现。
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    fireEvent.click(screen.getByRole('option', { name: /局部重写/ }));
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');
    // 解释按需出现：选了会改变结果的那一档才说，而不是常驻一行表单说明。
    expect(screen.getByTestId('workflow-hint').textContent).toContain('只替换你引用的那一段');
  });

  it('falls back to a plain answer when the quote a task depended on disappears', () => {
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(screen.getByRole('option', { name: /局部重写/ }));
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');

    act(() => useDocumentsStore.getState().setSelection('d1', null));
    expect(useAgentStore.getState().workflow).toBe('');
    // 作者必须被告知选择被谁挪走了，而不是眼看着控件自己跳。
    expect(screen.getByRole('alert').textContent).toContain('需要先选中一段文字');
  });

  it('offers contextual actions for a selected passage while leaving submission to the author', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.getByRole('group', { name: '选段操作' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '局部重写' }));
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('sends the chosen task type on the wire', async () => {
    const { sendMessage } = await import('../../services/agent');
    useAgentStore.getState().setWorkflow('continuity_check');
    await useAgentStore.getState().submit('alpha', 's1');
    // An empty draft never reaches the server, so seed one first.
    useAgentStore.getState().setDraft('s1', '检查伏笔');
    await useAgentStore.getState().submit('alpha', 's1');
    vi.mocked(sendMessage).mockClear();
    await useAgentStore.getState().submit('alpha', 's1');
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({ workflow: 'continuity_check' });
  });
});

vi.mock('../blueprint/services', async () => {
  const actual = await vi.importActual<typeof import('../blueprint/services')>('../blueprint/services');
  return {
    ...actual,
    fetchBlueprintChapters: vi.fn(async () => ({
      kind: 'ok',
      value: { items: [], next_cursor: null, has_more: false },
    })),
  };
});

describe('composer slash commands and target selection', () => {
  it('does not open the slash palette for text that is not a command', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.change(composerInput(), { target: { value: '/tmp' } });

    expect(screen.queryByRole('listbox', { name: '命令建议' })).toBeNull();
  });

  it('restores a reviewable compression preview when the session is reopened', async () => {
    const { fetchLatestAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-restored', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 9, expected_checkpoint_version: 0,
      summary: '恢复后仍能审阅的摘要。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const dialog = await screen.findByRole('dialog', { name: '压缩上下文预览' });
    expect(dialog.textContent).toContain(operation.summary);
    expect(screen.getByRole('button', { name: '确认压缩后续上下文' })).toBeTruthy();
    expect(fetchLatestAgentContextCompression).toHaveBeenCalledWith('alpha', 's1');
  });

  it('lets the author refresh a recovered running compression until its preview is ready', async () => {
    const { fetchAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-running', status: 'running' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: '',
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 9, expected_checkpoint_version: 0,
      summary: '', error_code: '', error_message: '', version: 1, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(fetchLatestAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    vi.mocked(fetchAgentContextCompression).mockResolvedValue({
      kind: 'ok', operation: { ...operation, status: 'preview_ready', summary: '恢复完成的摘要。', version: 2 },
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });

    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const dialog = await screen.findByRole('dialog', { name: '压缩上下文预览' });
    fireEvent.click(within(dialog).getByRole('button', { name: '检查压缩状态' }));

    expect(await screen.findByText('恢复完成的摘要。')).toBeTruthy();
    expect(fetchAgentContextCompression).toHaveBeenCalledWith('alpha', 's1', 'compress-running');
    expect(within(dialog).getByRole('button', { name: '确认压缩后续上下文' })).toBeTruthy();
  });

  it('shows a generated compression summary and changes later context only after explicit confirmation', async () => {
    const {
      createAgentContextCompression,
      confirmAgentContextCompression,
      cancelAgentContextCompression,
    } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-ui-1', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 14, expected_checkpoint_version: 0,
      summary: '作者希望主角去灯塔找到父亲留下的信。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(createAgentContextCompression).mockImplementation(async (_projectId, _sessionId, operationId) => ({
      kind: 'ok', operation: { ...operation, operation_id: operationId },
    }));
    vi.mocked(confirmAgentContextCompression).mockResolvedValue({
      kind: 'ok', operation: { ...operation, status: 'confirmed', version: 3 },
    });
    vi.mocked(confirmAgentContextCompression).mockClear();
    vi.mocked(cancelAgentContextCompression).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /压缩上下文/ }));
    const dialog = await screen.findByRole('dialog', { name: '压缩上下文预览' });
    expect(dialog.textContent).toContain(operation.summary);
    expect(dialog.textContent).toContain('14 条历史消息');
    expect(dialog.textContent).toContain('完整对话历史仍保留');
    expect(confirmAgentContextCompression).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: '确认压缩后续上下文' }));
    await waitFor(() => expect(confirmAgentContextCompression).toHaveBeenCalledWith(
      'alpha', 's1', vi.mocked(createAgentContextCompression).mock.calls[0][2], 0,
      expect.objectContaining({ context_version: 2, knowledge_mode: 'author' }),
    ));
    expect(cancelAgentContextCompression).not.toHaveBeenCalled();
    expect(await screen.findByText(/后续回合将使用第 1 版压缩上下文/)).toBeTruthy();
  });

  it('lets the author check a lost compression response without generating a second operation', async () => {
    const { createAgentContextCompression, fetchAgentContextCompression } = await import('../../services/agent');
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-ui-unknown', status: 'preview_ready' as const,
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 3, expected_checkpoint_version: 1,
      summary: '应保留人物没有寄出的信。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    vi.mocked(createAgentContextCompression).mockResolvedValue({ kind: 'unknown', detail: 'network' });
    vi.mocked(fetchAgentContextCompression).mockResolvedValue({ kind: 'ok', operation });
    vi.mocked(createAgentContextCompression).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: null, title: '未命名',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /压缩上下文/ }));
    expect(await screen.findByText(/结果未确认/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '检查压缩状态' }));

    expect(await screen.findByText(operation.summary)).toBeTruthy();
    expect(createAgentContextCompression).toHaveBeenCalledTimes(1);
    expect(fetchAgentContextCompression).toHaveBeenCalledWith(
      'alpha', 's1', vi.mocked(createAgentContextCompression).mock.calls[0][2],
    );
  });

  it('selects a project skill from the slash palette and sends only its reference', async () => {
    const { fetchAgentSkills, sendMessage } = await import('../../services/agent');
    vi.mocked(fetchAgentSkills).mockResolvedValue({
      kind: 'ok',
      items: [{ name: 'story-review', description: 'Review story material.', fingerprint: 'a'.repeat(64) }],
      hasMore: false,
    });
    vi.mocked(sendMessage).mockClear();
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'openai-compatible', model: 'story-model', status: 'ready',
        reasoningEffort: 'low', reasoningEffortOptions: [
          { value: 'low', label: 'Low' }, { value: 'high', label: 'High' },
        ],
      }),
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /story-review/ }));
    expect(screen.getByText('技能 · story-review')).toBeTruthy();

    fireEvent.change(composerInput(), { target: { value: '按流程检查这一段' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({
      skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('reasoning_effort');
  });

  it('selects a supported one-shot reasoning level from the slash palette', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'openai-compatible', model: 'story-model', status: 'ready',
        reasoningEffort: 'low', reasoningEffortOptions: [
          { value: 'low', label: 'Low' }, { value: 'high', label: 'High' },
        ],
      }),
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('option', { name: /思考强度 · High/ }));
    fireEvent.change(composerInput(), { target: { value: '按高强度检查这一段' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({ reasoningEffort: 'high' });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).not.toHaveProperty('reasoning_effort');
  });

  it('labels GLM-4.7-Flash choices as a thinking mode in the slash palette', () => {
    useSettingsStore.setState({
      projectId: 'alpha', status: 'ready', loading: false, detail: '',
      settings: settings({
        provider: 'glm', model: 'glm-4.7-flash', reasoningEffort: 'high', effectiveReasoningEffort: 'enabled',
        reasoningEffortOptions: [
          { value: 'none', label: '关闭思考' },
          { value: 'enabled', label: '开启思考' },
        ],
      }),
    });
    useAgentStore.getState().setDraft('s1', '/思考模式');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    const defaultThinking = screen.getByRole('option', { name: /思考模式 · 使用模型默认/ });
    expect(defaultThinking.textContent).toContain('当前模型默认：开启思考');
    expect(screen.getByRole('option', { name: /思考模式 · 开启思考/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /思考模式 · 关闭思考/ })).toBeTruthy();
  });

  it('shows workflows and targets in one command palette and selection never sends the draft', async () => {
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useAgentStore.getState().setDraft('s1', '/');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    expect(screen.getByRole('listbox', { name: '命令建议' })).toBeTruthy();
    expect(screen.getByRole('option', { name: /续写本章/ })).toBeTruthy();
    expect(screen.getByText('目标')).toBeTruthy();
    fireEvent.click(screen.getByRole('option', { name: /续写本章/ }));

    expect(useAgentStore.getState().workflow).toBe('continue_chapter');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('selecting the current chapter as target leaves the session binding alone and exposes task details secondarily', async () => {
    const { createSession, sendMessage } = await import('../../services/agent');
    vi.mocked(createSession).mockClear();
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '/本章');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('option', { name: /成果目标：第一章/ }));

    expect(screen.getByRole('status', { name: '产物目标' }).textContent).toContain('第一章');
    expect(useAgentStore.getState().sessions[0].chapter_id).toBe('ch_1');
    expect(createSession).not.toHaveBeenCalled();
    fireEvent.change(composerInput(), { target: { value: '继续写结尾' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1]).toMatchObject({
      targetSelection: { kind: 'chapter', id: 'ch_1' },
    });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toHaveProperty('target_selection', {
      kind: 'chapter', id: 'ch_1',
    });
    fireEvent.click(screen.getByRole('button', { name: '打开本章任务详情' }));
    expect(screen.getByRole('region', { name: '本章任务详情' })).toBeTruthy();
  });

  it('opens settings from the palette without submitting the draft', async () => {
    const onOpenSettings = vi.fn();
    const { sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useAgentStore.getState().setDraft('s1', '/Agent');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={onOpenSettings} />);

    fireEvent.click(screen.getByRole('option', { name: /Agent 设置/ }));

    expect(onOpenSettings).toHaveBeenCalledOnce();
    expect(sendMessage).not.toHaveBeenCalled();
  });
});

describe('composer project context mentions', () => {
  it('adds a searchable @ reference as a removable context tag and keeps it after later search failure', async () => {
    const { fetchAgentContextSuggestions, previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockReset();
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValueOnce({
      kind: 'ok',
      items: [{
        sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true,
      }],
      hasMore: false,
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '读取 @沈');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    await waitFor(() => expect(vi.mocked(fetchAgentContextSuggestions)).toHaveBeenCalled());
    expect(vi.mocked(fetchAgentContextSuggestions).mock.calls).toEqual([
      ['alpha', '沈', expect.objectContaining({ limit: 50, signal: expect.any(AbortSignal) })],
    ]);
    fireEvent.click(await screen.findByRole('option', { name: /^示例人物\s+角色$/ }));
    expect(screen.getByRole('list', { name: '本次请求的上下文' }).textContent).toContain('示例人物');
    expect(vi.mocked(fetchAgentContextSuggestions)).toHaveBeenCalledWith(
      'alpha', '沈', expect.objectContaining({ limit: 50, signal: expect.any(AbortSignal) }),
    );

    vi.mocked(fetchAgentContextSuggestions).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    const input = composerInput();
    fireEvent.change(input, { target: { value: '读取 @不存在' } });
    input.setSelectionRange(input.value.length, input.value.length);
    fireEvent.select(input);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('list', { name: '本次请求的上下文' }).textContent).toContain('示例人物');

    fireEvent.change(composerInput(), { target: { value: '继续读示例人物' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(vi.mocked(previewAgentContext)).toHaveBeenCalled());
    expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject({
      source_ids: ['entity:ent_character'],
      knowledge_mode: 'author',
    });
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({
      knowledge_mode: 'author',
      source_ids: ['entity:ent_character'],
    });

    fireEvent.click(screen.getByRole('button', { name: '移除上下文 角色：示例人物' }));
    expect(screen.queryByRole('list', { name: '本次请求的上下文' })).toBeNull();
  });

  it('sets an independent character knowledge mode from slash and carries it through preview, skills, and submission', async () => {
    const { fetchAgentContextSuggestions, fetchAgentSkills, previewAgentContext, sendMessage } =
      await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true }],
      hasMore: false,
    });
    vi.mocked(fetchAgentSkills).mockResolvedValue({ kind: 'ok', items: [], hasMore: false });
    vi.mocked(sendMessage).mockResolvedValue({ kind: 'accepted', turn: { id: 'turn_pov' } } as never);
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '继续写 /视角');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /人物.*示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');

    const skillsInput = composerInput();
    fireEvent.change(skillsInput, { target: { value: '继续写 /' } });
    skillsInput.setSelectionRange(skillsInput.value.length, skillsInput.value.length);
    fireEvent.select(skillsInput);
    await waitFor(() => expect(vi.mocked(fetchAgentSkills)).toHaveBeenCalledWith(
      'alpha', 's1', expect.objectContaining({ viewer_entity_id: 'ent_character' }), '',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    ));

    fireEvent.change(composerInput(), { target: { value: '继续写这一章' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(vi.mocked(previewAgentContext)).toHaveBeenCalled());
    expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject({
      context_version: 2,
      knowledge_mode: 'character',
      viewer_entity_id: 'ent_character',
    });
    await waitFor(() => expect(vi.mocked(sendMessage)).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({
      context_version: 2,
      knowledge_mode: 'character',
      viewer_entity_id: 'ent_character',
      source_ids: [],
    });
  });

  it('keeps @ references independent from POV and preserves them when slash mode changes', async () => {
    const { fetchAgentContextSuggestions } = await import('../../services/agent');
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_character', kind: 'character', label: '示例人物', detail: '角色', selectable: true }],
      hasMore: false,
    });
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '读取 @沈');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(await screen.findByRole('option', { name: /^示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('作者');
    expect(screen.getByRole('list', { name: '本次请求的上下文' }).textContent).toContain('示例人物');

    const input = composerInput();
    fireEvent.change(input, { target: { value: '读取 /视角' } });
    input.setSelectionRange(input.value.length, input.value.length);
    fireEvent.select(input);
    expect(screen.queryByRole('option', { name: /设为本次视角/ })).toBeNull();
    fireEvent.click(await screen.findByRole('option', { name: /人物.*示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');
    expect(screen.getByRole('list', { name: '本次请求的上下文' }).textContent).toContain('示例人物');

    fireEvent.change(composerInput(), { target: { value: '读取 @沈' } });
    const mentionInput = composerInput();
    mentionInput.setSelectionRange(mentionInput.value.length, mentionInput.value.length);
    fireEvent.select(mentionInput);
    fireEvent.click(await screen.findByRole('option', { name: /^示例人物/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('示例人物');

    fireEvent.change(composerInput(), { target: { value: '读取 /作者' } });
    const authorInput = composerInput();
    authorInput.setSelectionRange(authorInput.value.length, authorInput.value.length);
    fireEvent.select(authorInput);
    fireEvent.click(await screen.findByRole('option', { name: /^知识范围 · 作者/ }));
    expect(screen.getByTestId('pov-status').textContent).toContain('作者');
    expect(screen.getByRole('list', { name: '本次请求的上下文' }).textContent).toContain('示例人物');
  });
});

describe('composer document import', () => {
  it('opens the picker and leaves the draft untouched when the chooser is canceled', () => {
    const importDocumentBatch = vi.fn();
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '取消选择后保留我');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const picker = screen.getByTestId('composer-document-import') as HTMLInputElement;
    const click = vi.spyOn(picker, 'click');

    fireEvent.click(screen.getByRole('button', { name: '上传文档' }));

    expect(click).toHaveBeenCalledOnce();
    expect(importDocumentBatch).not.toHaveBeenCalled();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('取消选择后保留我');
  });

  it('imports Markdown from the plus button, adds successful documents as @ references, and preserves the draft', async () => {
    const importDocumentBatch = vi.fn(async (_projectId: string, _batchId: string, items: Array<{ path: string; content: string }>) => ({
      kind: 'ok' as const,
      imported: items.length,
      skipped: 0,
      conflicts: 0,
      rejected: 0,
      items: items.map((item) => ({
        path: item.path,
        status: 'imported' as const,
        document_id: 'doc_new',
      })),
    }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '先保留这条写作要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '上传文档' }));
    const picker = screen.getByTestId('composer-document-import');
    expect(picker).toBeTruthy();
    expect((picker as HTMLInputElement).accept).toBe('.md,text/markdown');

    fireEvent.change(picker as HTMLInputElement, {
      target: {
        files: [{
          name: '新章节.md',
          size: 20,
          webkitRelativePath: '章节/新章节.md',
          text: async () => '# 新章节\n正文',
        }],
      },
    });

    await waitFor(() => expect(importDocumentBatch).toHaveBeenCalledWith(
      'alpha',
      expect.stringMatching(/^import-/),
      [{ path: '章节/新章节.md', content: '# 新章节\n正文' }],
    ));
    expect(await screen.findByText('文档：新章节')).toBeTruthy();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('先保留这条写作要求');
    expect(screen.getByRole('list', { name: '文档导入结果' }).textContent).toContain('已导入');
  });

  it('reports conflict, unsupported format, and oversized files individually without attaching a conflict', async () => {
    const importDocumentBatch = vi.fn(async (_projectId: string, _batchId: string, items: Array<{ path: string; content: string }>) => ({
      kind: 'ok' as const,
      imported: 0,
      skipped: 0,
      conflicts: 1,
      rejected: 0,
      items: items.map((item) => ({ path: item.path, status: 'conflict' as const, error_code: 'already_exists' })),
    }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(screen.getByTestId('composer-document-import'), {
      target: {
        files: [
          { name: '冲突.md', size: 2, webkitRelativePath: '', text: async () => '正文' },
          { name: '不支持.txt', size: 2, webkitRelativePath: '', text: vi.fn() },
          { name: '超限.md', size: 2_000_001, webkitRelativePath: '', text: vi.fn() },
        ],
      },
    });

    const report = await screen.findByRole('list', { name: '文档导入结果' });
    expect(importDocumentBatch).toHaveBeenCalledWith(
      'alpha',
      expect.stringMatching(/^import-/),
      [{ path: '冲突.md', content: '正文' }],
    );
    expect(report.textContent).toContain('名称冲突');
    expect(report.textContent).toContain('unsupported_type');
    expect(report.textContent).toContain('too_large');
    expect(screen.queryByText('文档：冲突')).toBeNull();
  });

  it('does not add a context reference or clear the draft when import fails', async () => {
    const importDocumentBatch = vi.fn(async () => ({ kind: 'failed' as const, detail: 'network' }));
    useTreeStore.setState({ projectId: 'alpha', runImport: importDocumentBatch });
    useAgentStore.getState().setDraft('s1', '断线时也保留这条要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '上传文档' }));
    const picker = screen.getByTestId('composer-document-import');
    fireEvent.change(picker as HTMLInputElement, {
      target: {
        files: [{ name: '未导入.md', size: 2, webkitRelativePath: '', text: async () => '正文' }],
      },
    });

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.queryByText('文档：未导入.md')).toBeNull();
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('断线时也保留这条要求');
  });
});

describe('本次参考资料预览', () => {
  it('shows backend-filtered sources and gaps, and carries author pins/exclusions into the turn', async () => {
    const { previewAgentContext } = await import('../../services/agent');
    const { sendMessage } = await import('../../services/agent');
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '检查门外的人');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.change(composerInput(), { target: { value: '检查门外的人 @' } });
    fireEvent.click(screen.getByRole('option', { name: /管理自动参考范围/ }));
    expect(await screen.findByText('门外人现身')).toBeTruthy();
    await waitFor(() =>
      expect((screen.getByRole('combobox', { name: '故事时点' }) as HTMLSelectElement).value).toBe('pos_1'),
    );
    // 三段式（Figma 217）：会进入的 / 被排除的 / 预算。缺口数在预算里，明细直接列出来。
    expect(screen.getByTestId('reference-included').textContent).toContain('门外人现身');
    expect(screen.getByTestId('reference-included').querySelector('[data-testid="context-source-card"]')).toBeTruthy();
    expect(screen.getByTestId('reference-budget').textContent).toContain('存在未标认知资料');
    expect(screen.getByTestId('reference-excluded')).toBeTruthy();
    expect(screen.getByTestId('reference-excluded').textContent).toContain('角色视角不可见');
    expect(screen.getByTestId('reference-excluded').textContent).not.toContain('绝不能展示的来源正文');
    expect(vi.mocked(previewAgentContext)).toHaveBeenLastCalledWith('alpha', 's1', expect.objectContaining({
      query: '检查门外的人', knowledge_mode: 'author', story_position_id: 'pos_1',
    }));

    fireEvent.click(screen.getByRole('button', { name: '固定来源 门外人现身' }));
    expect(vi.mocked(previewAgentContext)).toHaveBeenLastCalledWith('alpha', 's1', expect.objectContaining({
      story_position_id: 'pos_1', source_ids: ['event:evt_1'], excluded_source_ids: [],
    }));
    await screen.findByRole('button', { name: '排除来源 门外人现身' });
    fireEvent.click(screen.getByRole('button', { name: '排除来源 门外人现身' }));

    fireEvent.change(screen.getByRole('combobox', { name: '读者披露位置' }), { target: { value: 'pos_20' } });
    await waitFor(() =>
      expect(vi.mocked(previewAgentContext).mock.calls.at(-1)?.[2]).toMatchObject({
        story_position_id: 'pos_1', reader_position_id: 'pos_20',
      }),
    );

    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(sendMessage).toHaveBeenCalled());
    expect(vi.mocked(sendMessage).mock.calls.at(-1)?.[1].context).toMatchObject({
      scene: 'chapter_generation', query: '检查门外的人',
      source_ids: [], excluded_source_ids: ['event:evt_1'],
      story_position_id: 'pos_1', reader_position_id: 'pos_20',
      context_preparation_id: 'agentprep-ctx', context_fingerprint: 'ctx-fp',
    });
  });

  it('blocks sending when the server preview changes after the visible preview', async () => {
    const { previewAgentContext, sendMessage } = await import('../../services/agent');
    vi.mocked(sendMessage).mockClear();
    useAgentStore.setState({
      sessions: [{
        id: 's1', project_id: 'alpha', agent_id: 'story', chapter_id: 'ch_1', title: '第一章',
        context: {}, authorization_mode: 'ask', created_at: '', updated_at: '', archived: false,
      }],
    });
    useAgentStore.getState().setDraft('s1', '继续写');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.change(composerInput(), { target: { value: '继续写 @' } });
    fireEvent.click(screen.getByRole('option', { name: /管理自动参考范围/ }));
    expect(await screen.findByText('门外人现身')).toBeTruthy();
    await waitFor(() => expect(vi.mocked(previewAgentContext).mock.calls.length).toBeGreaterThan(0));

    vi.mocked(previewAgentContext).mockResolvedValueOnce({
      kind: 'ok',
      preview: {
        project_id: 'alpha', session_id: 's1', scene: 'chapter_generation', chapter_id: 'ch_1', scope: 'author',
        context_version: 2, work_scope: 'project', knowledge_mode: 'author',
        fingerprint: 'changed-fingerprint', preparation_id: 'agentprep-changed', viewer_filter_applied: false,
        purpose_applied: 'author_view', manifest: [], coverage_gaps: [],
        budget: { selected_count: 0, used_chars: 0, max_chars: 50000 }, pins: { resolved: [], refused: [] },
      },
    });

    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(await screen.findByText('参考资料在预览后发生了变化；请检查更新后的清单，再次发送。')).toBeTruthy();
    expect(sendMessage).not.toHaveBeenCalled();
  });
});

describe('composer 授权表达（F03 / U02）', () => {
  it('图标入口说明当前授权，改档要走服务端', async () => {
    const { setAuthorizationMode } = await import('../../services/agent');
    useAgentStore.setState({
      sessions: [
        {
          id: 's1',
          project_id: 'alpha',
          agent_id: 'story',
          chapter_id: null,
          title: '续写',
          context: {},
          authorization_mode: 'ask',
          created_at: '2026-09-25T00:00:00+00:00',
          updated_at: '2026-09-25T00:00:00+00:00',
          archived: false,
        },
      ],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(modeTrigger().getAttribute('aria-label')).toBe('授权模式：请求批准');
    // 默认档不常驻解释行。
    expect(screen.queryByText(/每次写入或修改项目内容前/)).toBeNull();

    fireEvent.click(modeTrigger());
    expect(screen.getByRole('dialog', { name: '授权模式' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /完全访问权限/ }).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(screen.getByRole('button', { name: /完全访问权限/ }));
    expect(vi.mocked(setAuthorizationMode)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(setAuthorizationMode).mock.calls[0]).toEqual(['alpha', 's1', 'full']);
  });

  it('打开授权面板或查看选项不会改变授权', async () => {
    const { setAuthorizationMode } = await import('../../services/agent');
    vi.mocked(setAuthorizationMode).mockClear();
    useAgentStore.setState({
      sessions: [
        {
          id: 's1',
          project_id: 'alpha',
          agent_id: 'story',
          chapter_id: null,
          title: '续写',
          context: {},
          authorization_mode: 'ask',
          created_at: '2026-09-25T00:00:00+00:00',
          updated_at: '2026-09-25T00:00:00+00:00',
          archived: false,
        },
      ],
    });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(modeTrigger());
    fireEvent.keyDown(screen.getByRole('dialog', { name: '授权模式' }), { key: 'ArrowDown' });
    expect(setAuthorizationMode).not.toHaveBeenCalled();
    expect(useAgentStore.getState().sessions[0].authorization_mode).toBe('ask');
  });
});

/** 空 vault 的真形状（实测 `GET /api/story/model-settings`）：provider=offline、model 空。 */
const settings = (overrides: Partial<ModelSettings> = {}): ModelSettings => ({
  provider: 'offline',
  baseUrl: '',
  model: '',
  timeoutSeconds: 30,
  contextWindow: null,
  contextWindowSource: '',
  reasoningEffort: 'none',
  effectiveReasoningEffort: 'none',
  reasoningEffortFallback: null,
  reasoningEffortOptions: [{ value: 'none', label: '不推理' }],
  hasApiKey: false,
  secretStorage: 'none',
  status: 'offline',
  scope: '__global__',
  ...overrides,
});

describe('composer 模型摘要（F03 / U03）', () => {
  beforeEach(() => {
    useSettingsStore.setState({ projectId: 'alpha', settings: null, loading: false, status: 'idle', detail: '' });
  });

  const summary = () => screen.getByTestId('model-summary');

  it('服务端配好模型时说出真名，而不是「未配置模型」', () => {
    // F01 实测到的那格假话：桩 provider 已经写进服务端配置且写入成功，
    // 界面仍然显示「未配置模型」—— 因为 Composer 硬传 models={[]}。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'glm-5.3-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('openai');
    expect(summary().textContent).toContain('glm-5.3-flash');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('没配模型时明说没配，并给出设置入口', () => {
    useSettingsStore.setState({ status: 'ready', settings: settings() });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('未配置模型');
    expect(screen.getByRole('button', { name: /模型设置/ })).toBeTruthy();
  });

  it('读取失败不等于没配：两句不同的话，不许塌成同一格', () => {
    useSettingsStore.setState({ status: 'failed', settings: null, detail: 'network' });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('读取模型配置失败');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('还在读的时候不许先断言「没配」', () => {
    useSettingsStore.setState({ status: 'loading', settings: null });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(summary().textContent).toContain('读取中');
    expect(summary().textContent).not.toContain('未配置模型');
  });

  it('不再摆一个永远点不动的模型下拉', () => {
    // 那是一个假 affordance：`models={[]}` 之下它只可能是禁用的，作者点了什么也发生不了。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'glm-5.3-flash', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByRole('combobox', { name: '模型' })).toBeNull();
  });

  it('摘要只读：不许从浏览器提交 provider 权威字段', () => {
    // RTK §7：provider/baseUrl/model/密钥只能来自服务端配置快照。
    useSettingsStore.setState({ status: 'ready', settings: settings({ provider: 'openai', model: 'm', status: 'configured', hasApiKey: true }) });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(screen.queryByRole('combobox', { name: '模型' })).toBeNull();
    expect(summary().querySelector('select, input')).toBeNull();
  });
});

describe('composer 提交与草稿（F03 验收）', () => {
  it('请求待定期间第二次提交是空操作', async () => {
    const { sendMessage } = await import('../../services/agent');
    const mock = vi.mocked(sendMessage);
    const previous = mock.getMockImplementation();
    // 计数从这条用例起算：同一个模块级 mock 在本文件前一条用例里也被调过，
    // 不清零就会把邻居的调用记到我头上（第一版正是这样误判成"守卫没生效"）。
    mock.mockClear();
    // 故意让它悬着：`fireEvent` 会把微任务冲干净，若 mock 立刻 resolve，
    // 第二击时那一笔早已落地 —— 那样测的就不是"待定期间"（第一版就是这么误判过一次）。
    let resolveFirst!: (result: Awaited<ReturnType<typeof sendMessage>>) => void;
    mock.mockImplementation(() => new Promise((resolve) => { resolveFirst = resolve; }));
    useAgentStore.getState().setDraft('s1', '写一段');
    const store = useAgentStore.getState();
    const first = store.submit('alpha', 's1');
    const second = store.submit('alpha', 's1');
    expect(await second).toBe('in-flight');
    expect(mock).toHaveBeenCalledTimes(1);
    resolveFirst({ kind: 'failed', detail: 'stubbed' });
    await first;
    mock.mockImplementation(previous ?? (async () => ({ kind: 'failed', detail: 'stubbed' })));
  });

  it('首连失败保留原文并以同一请求和上下文显式重试', async () => {
    const agentService = await import('../../services/agent');
    const send = vi.mocked(agentService.sendMessage);
    const preview = vi.mocked(agentService.previewAgentContext);
    send.mockClear();
    preview.mockClear();
    send
      .mockResolvedValueOnce({ kind: 'failed', detail: 'network' })
      .mockResolvedValueOnce({
        kind: 'accepted', created: false, session: {} as never, turn: { id: 'turn_recovered' } as never,
      });
    useAgentStore.getState().setDraft('s1', '断线也要保留这句写作要求');
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect((await screen.findByRole('alert')).textContent).toContain('提交结果未知');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('断线也要保留这句写作要求');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).readOnly).toBe(true);
    expect(screen.getByRole('button', { name: '核对并重试原请求' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '核对并重试原请求' }));
    await waitFor(() => expect(useAgentStore.getState().pending.s1).toBeUndefined());
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls[1][1]).toEqual(send.mock.calls[0][1]);
    expect(preview).not.toHaveBeenCalled();
    expect(useAgentStore.getState().drafts.s1).toBe('');
  });

  it('切走再切回，草稿一字不丢', () => {
    useAgentStore.getState().setDraft('s1', '第一章的结尾');
    const { rerender } = render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('第一章的结尾');
    rerender(<Composer projectId="alpha" sessionId="s2" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('');
    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('第一章的结尾');
  });

  it('会话还没落地时打的字不许丢', () => {
    // 点「新建创作任务」到 sessionId 真的回来之间有一小段窗口。以前 onChange 是
    // `if (sessionId) setDraft(...)`：那一段里打的字看起来进了框，实际一个字节都没存 ——
    // 发送键永远灰着，作者写好的那句话凭空消失。浏览器规格 novel-workflow 撞在这上面
    // （旧的 tab 控件慢一拍，把竞态掩盖了）。
    const { rerender } = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);
    const box = screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: '先把这句写下来' } });
    expect(box.value).toBe('先把这句写下来');

    // 同一条 Composer 等到 sessionId 落地（不是重新挂载一个）。
    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(useAgentStore.getState().drafts['s1']).toBe('先把这句写下来');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value).toBe('先把这句写下来');
  });
});

describe('composer prefill from the manuscript side (B13)', () => {
  it('takes a prefilled line into the bound session draft without sending it', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('讨论《第一章》（章 ch-1）：');
    });

    // 预填落在草稿槽里等作者改，不是替他发出去。
    expect(useAgentStore.getState().drafts['s1']).toBe('讨论《第一章》（章 ch-1）：');
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('讨论《第一章》（章 ch-1）：');
  });

  it('keeps a prefill typed before a session exists, and writes it through once one lands', () => {
    const { rerender } = render(<Composer projectId="alpha" sessionId={null} onOpenSettings={vi.fn()} />);

    act(() => {
      useAgentStore.getState().prefillComposer('审阅本章已保存正文：保存版本 rev-ch-1。');
    });
    expect((screen.getByRole('textbox', { name: '创作要求' }) as HTMLTextAreaElement).value)
      .toBe('审阅本章已保存正文：保存版本 rev-ch-1。');

    rerender(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(useAgentStore.getState().drafts['s1']).toBe('审阅本章已保存正文：保存版本 rev-ch-1。');
  });
});

describe('任务章与浏览章不一致（B10）', () => {
  const row = (id: string, chapterId: string | null, title: string) => ({
    id,
    project_id: 'alpha',
    agent_id: 'story',
    chapter_id: chapterId,
    title,
    context: {},
    authorization_mode: 'ask' as const,
    created_at: '',
    updated_at: '',
    archived: false,
  });

  it('不把要求悄悄发给另一章：先让作者选「新建本章会话」或「切到本章任务」', async () => {
    const onSelectTask = vi.fn();
    const onSessionCreated = vi.fn();
    const { createSession } = await import('../../services/agent');
    vi.mocked(createSession).mockResolvedValue({
      kind: 'ok',
      session: row('s_new', 'ch_2', '未命名任务'),
    });
    useAgentStore.setState({
      sessions: [row('s1', 'ch_1', '第一章任务'), row('s2', 'ch_2', '第二章任务')],
    });
    render(
      <Composer
        projectId="alpha"
        sessionId="s1"
        onOpenSettings={vi.fn()}
        browsedChapterId="ch_2"
        onSelectTask={onSelectTask}
        onSessionCreated={onSessionCreated}
      />,
    );

    const notice = await screen.findByTestId('chapter-mismatch-notice');
    expect(notice.textContent).toContain('另一章');

    fireEvent.click(within(notice).getByRole('button', { name: '切到本章任务' }));
    expect(onSelectTask).toHaveBeenCalledWith('s2');

    fireEvent.click(within(notice).getByRole('button', { name: '新建本章会话' }));
    await waitFor(() =>
      expect(createSession).toHaveBeenCalledWith('alpha', expect.objectContaining({ chapterId: 'ch_2' })),
    );
    await waitFor(() => expect(onSessionCreated).toHaveBeenCalledWith('s_new'));
  });

  it('同一章时不打扰作者', async () => {
    useAgentStore.setState({ sessions: [row('s1', 'ch_2', '第二章任务')] });
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} browsedChapterId="ch_2" />);

    expect(screen.queryByTestId('chapter-mismatch-notice')).toBeNull();
  });
});
