import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';

import { Composer } from './Composer';
import { useAgentStore } from '../../state/agent';
import { useDocumentsStore, type DocumentDraft } from '../../state/documents';
import { useSettingsStore, type ModelSettings } from '../../state/settings';

vi.mock('../../services/agent', async () => {
  const actual = await vi.importActual<typeof import('../../services/agent')>('../../services/agent');
  return {
    ...actual,
    fetchSessionPage: vi.fn(async () => ({ kind: 'ok', sessions: [], nextCursor: null, hasMore: false })),
    sendMessage: vi.fn(async () => ({ kind: 'failed', detail: 'stubbed' })),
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
  ...overrides,
});

beforeEach(() => {
  useAgentStore.getState().reset();
  useDocumentsStore.setState({ activeDocumentId: 'd1', openDocuments: [draft()] });
});

const tabs = () => Array.from(document.querySelectorAll('[aria-label="任务类型"] button'));
const tab = (label: string) => tabs().find((node) => node.textContent === label);

describe('composer task type', () => {
  it('offers the three delivered tasks plus a plain answer', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    expect(tabs().map((node) => node.textContent)).toEqual([
      '普通回答',
      '续写本章',
      '局部重写',
      '连续性检查',
    ]);
  });

  it('will not let a passage rewrite be chosen without a quoted range', () => {
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    const rewrite = tab('局部重写');
    expect(rewrite?.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(rewrite as Element);
    expect(useAgentStore.getState().workflow).toBe('');
    // An inert option must not even start the fallback dance: nothing was chosen, so
    // there is nothing to explain away.
    expect(screen.queryByRole('alert')).toBeNull();

    // With a real selection the same click works, and the hint says what will happen.
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    fireEvent.click(tab('局部重写') as Element);
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');
    expect(screen.getAllByRole('status').map((node) => node.textContent).join(' ')).toContain('只替换你引用的那一段');
  });

  it('falls back to a plain answer when the quote a task depended on disappears', () => {
    act(() => useDocumentsStore.getState().setSelection('d1', { start: 0, end: 5 }));
    render(<Composer projectId="alpha" sessionId="s1" onOpenSettings={vi.fn()} />);
    fireEvent.click(tab('局部重写') as Element);
    expect(useAgentStore.getState().workflow).toBe('rewrite_selection');

    act(() => useDocumentsStore.getState().setSelection('d1', null));
    expect(useAgentStore.getState().workflow).toBe('');
    // The author must be told why the choice moved, not watch a control jump on its own.
    expect(screen.getByRole('alert').textContent).toContain('需要先选中一段文字');
  });

  it('sends the chosen task type on the wire', async () => {
    const { sendMessage } = await import('../../services/agent');
    useAgentStore.getState().setWorkflow('continuity_check');
    await useAgentStore.getState().submit('alpha', 's1');
    // An empty draft never reaches the server, so seed one first.
    useAgentStore.getState().setDraft('s1', '检查伏笔');
    await useAgentStore.getState().submit('alpha', 's1');
    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(sendMessage).mock.calls[0][1]).toMatchObject({ workflow: 'continuity_check' });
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
    mock.mockImplementation(() => new Promise(() => {}) as ReturnType<typeof sendMessage>);
    useAgentStore.getState().setDraft('s1', '写一段');
    const store = useAgentStore.getState();
    const first = store.submit('alpha', 's1');
    const second = store.submit('alpha', 's1');
    expect(await second).toBe('in-flight');
    expect(mock).toHaveBeenCalledTimes(1);
    void first;
    mock.mockImplementation(previous ?? (async () => ({ kind: 'failed', detail: 'stubbed' })));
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
});
