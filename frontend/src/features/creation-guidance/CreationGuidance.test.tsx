import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CreationGuidance } from './CreationGuidance';
import { readCreationGuide, updateCreationGuide, readGuideOperation, type CreationGuide } from './service';
import { useAgentStore } from '../../state/agent';
import { ChapterActions } from '../chapters/ChapterActions';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';
import { fetchEntities } from '../../services/story';

vi.mock('../../services/story', async original => ({
  ...await original<typeof import('../../services/story')>(), fetchEntities: vi.fn(),
}));

vi.mock('./service', async (importOriginal) => ({
  ...await importOriginal<typeof import('./service')>(),
  readCreationGuide: vi.fn(), updateCreationGuide: vi.fn(), readGuideOperation: vi.fn(),
}));
const initial: CreationGuide = {
  project_id: 'alpha', instance: 'instance1', eligible: true, phase: 'exploring', fingerprint: 'f1',
  control: { version: 0, status: 'idle', skipped: [], source_book_revision_id: null, target_chapter_id: null },
  facts: { manuscript: 'absent', materials: false, book_alignment: 'empty' },
  blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: null, content_hash: 'hash', source_changed: false },
  chapter: null,
};

beforeEach(() => {
  vi.resetAllMocks();
  useAgentStore.getState().reset();
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: initial });
});

describe('聊天中的新作品起步', () => {
  it('采用新版后可直接复核资料来源，不要求重建资料或发送消息', async () => {
    const guide: CreationGuide = { ...initial, book_settings_available:true,
      phase:'materials_discussion', control:{ ...initial.control!, status:'active',source_book_revision_id:'r1' },
      facts:{ ...initial.facts, materials:true, book_alignment:'adopted' },
      blueprint:{ ...initial.blueprint, adopted_revision_id:'r2',source_changed:true } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind:'ok', value:guide });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind:'ok' });
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    expect(screen.queryByText('为角色拟声音卡')).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:'已核对，沿用已有资料'}));
    await waitFor(() => expect(updateCreationGuide).toHaveBeenCalledWith('alpha', expect.objectContaining({
      action:'use_current_blueprint', book_revision_id:'r2',session_id:'s1',
    })));
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
  it('引导展开才核对活动角色，已建档可选拟声音卡或继续规划，不自动预填', async () => {
    const guide: CreationGuide = { ...initial, book_settings_available:true,
      phase:'chapter_planning', control:{ ...initial.control!, status:'active' },
      facts:{ ...initial.facts, materials:true, book_alignment:'adopted' },
      blueprint:{ ...initial.blueprint, adopted_revision_id:'r1' } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind:'ok', value:guide });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind:'ok', entities:[], options:[], hasMore:false })
      .mockResolvedValueOnce({ kind:'failed', detail:'network' })
      .mockResolvedValue({kind:'ok', entities:[{project_id:'alpha',id:'b',name:'小满',kind:'character',status:'active'}],options:[],hasMore:true} as never);
    const open = vi.fn();
    const navigation = { projectId: 'alpha', sessionId: 's1', open, task: vi.fn(), document: vi.fn(), workflow: vi.fn() };
    render(<ChapterActions.Provider value={navigation}>
      <CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />
    </ChapterActions.Provider>);
    const toggle = await screen.findByTestId('creation-guide-toggle');
    expect(fetchEntities).not.toHaveBeenCalled();
    fireEvent.click(toggle);
    await waitFor(() => expect(fetchEntities).toHaveBeenCalledWith('alpha', {kind:'character',status:'active',limit:1}, expect.any(AbortSignal)));
    expect(screen.queryByText('为角色拟声音卡')).toBeNull();
    act(() => notifyChapterWorkflow('alpha', 'canon'));
    fireEvent.click(await screen.findByRole('button', {name:'重新核对角色'}));
    fireEvent.click(await screen.findByRole('button', {name:'为角色拟声音卡'}));
    fireEvent.click(await screen.findByRole('button', { name: /小满/ }));
    await waitFor(() => expect(open).toHaveBeenCalledWith({kind:'story-entity',entityId:'b'}));
    expect(screen.getByRole('button', {name:'规划首章蓝图'})).toBeTruthy();
    expect(useAgentStore.getState().composerRequest).toBeNull();
    expect(updateCreationGuide).not.toHaveBeenCalled();
  });
  it('普通反馈后仅展示新回复核对过的建议，暂不引导绑定新回合且不会预填', async () => {
    const first: CreationGuide = { ...initial, suggestion: { step: 'discuss_book', turn_id: 't1' } };
    const next: CreationGuide = { ...initial, fingerprint: 'f2', suggestion: { step: 'discuss_book', turn_id: 't2' } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: first });
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="t1" />);
    await screen.findByRole('button', { name: '开始梳理全书蓝图' });
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: next });
    view.rerender(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="t2" />);
    expect(screen.queryByRole('region', { name: '本轮创作建议' })).toBeNull();
    await screen.findByRole('button', { name: '开始梳理全书蓝图' });
    expect(updateCreationGuide).not.toHaveBeenCalled();
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'ok' });
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, control: { ...initial.control!, status: 'dismissed', version: 1 },
    } });
    fireEvent.click(screen.getByRole('button', { name: '暂不引导' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: '本轮创作建议' })).toBeNull());
    expect(updateCreationGuide).toHaveBeenCalledTimes(1);
    expect(updateCreationGuide).toHaveBeenCalledWith('alpha', {
      action: 'dismiss', session_id: 's1', expected_version: 0, suggestion_turn_id: 't2',
      expected_fingerprint: 'f2', instance: 'instance1', operation_id: expect.any(String),
    });
    fireEvent.focus(window);
    await act(async () => {});
    expect(view.container.textContent).toBe('');
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('切换对话后迟到的暂不引导回执不会干扰新会话', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, suggestion: { step: 'discuss_book', turn_id: 't1' },
    } });
    let settle!: () => void;
    vi.mocked(updateCreationGuide).mockImplementation(() => new Promise(resolve => {
      settle = () => resolve({ kind: 'unknown' });
    }));
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="t1" />);
    fireEvent.click(await screen.findByRole('button', { name: '暂不引导' }));
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, suggestion: { step: 'choose_chapter', turn_id: 't2' },
    } });
    view.rerender(<CreationGuidance projectId="alpha" sessionId="s2" replyTurnId="t2" />);
    await screen.findByRole('button', { name: '核对目标章节' });
    await act(async () => { settle(); });
    expect(screen.queryByRole('button', { name: '核对引导操作' })).toBeNull();
    expect(screen.getByRole('button', { name: '核对目标章节' }).hasAttribute('disabled')).toBe(false);
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('切走作品后迟到的启动回执不会给另一个输入框预填', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, suggestion: { step: 'discuss_book', turn_id: 'turn1' },
    } });
    let settle!: () => void;
    vi.mocked(updateCreationGuide).mockImplementation(() => new Promise(resolve => {
      settle = () => resolve({ kind: 'ok' });
    }));
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="turn1" />);
    fireEvent.click(await screen.findByRole('button', { name: '开始梳理全书蓝图' }));
    view.unmount();
    await act(async () => { settle(); });
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
  it('跨章建议只预填范围讨论，不启动引导或连写', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, suggestion: { step: 'choose_range', turn_id: 'turn1' },
    } });
    render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="turn1" />);
    fireEvent.click(await screen.findByRole('button', { name: '核对连写范围' }));
    await waitFor(() => expect(useAgentStore.getState().composerRequest?.text).toContain('章节顺序'));
    expect(updateCreationGuide).not.toHaveBeenCalled();
  });
  it('只在对应的最新回复提供蓝图入口，作者点击才启动和预填', async () => {
    const offer: CreationGuide = { ...initial, suggestion: { step: 'discuss_book', turn_id: 'turn1' } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: offer });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'ok' });
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="turn2" />);
    await act(async () => {});
    expect(view.container.textContent).toBe('');
    view.rerender(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="turn1" />);
    const button = await screen.findByRole('button', { name: '开始梳理全书蓝图' });
    expect(updateCreationGuide).not.toHaveBeenCalled();
    fireEvent.click(button);
    await waitFor(() => expect(updateCreationGuide).toHaveBeenCalledWith('alpha', expect.objectContaining({
      action: 'start', expected_version: 0, suggestion_turn_id: 'turn1', expected_fingerprint: 'f1', instance: 'instance1',
    })));
    await waitFor(() => expect(useAgentStore.getState().composerRequest?.text).toContain('只讨论'));
  });

  it('过期建议只刷新，不发送、不预填', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, suggestion: { step: 'discuss_book', turn_id: 'turn1' },
    } });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'conflict' });
    render(<CreationGuidance projectId="alpha" sessionId="s1" replyTurnId="turn1" />);
    fireEvent.click(await screen.findByRole('button', { name: '开始梳理全书蓝图' }));
    await screen.findByText(/引导或蓝图已有变化/);
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
  it('未启动的会话不提供常驻按钮，也不自动创建内容', async () => {
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    await act(async () => {});
    expect(container.textContent).toBe('');
    expect(updateCreationGuide).not.toHaveBeenCalled();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('首页没有会话时不读取、不新增起步区', () => {
    const { container } = render(<CreationGuidance projectId="alpha" sessionId={null} onOpenBlueprint={vi.fn()} />);
    expect(container.textContent).toBe('');
    expect(readCreationGuide).not.toHaveBeenCalled();
  });

  it('未参与的聊天读取失败保持安静；已参与的流程可只读重试', async () => {
    vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'failed' });
    const quiet = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await act(async () => {});
    expect(quiet.container.textContent).toBe('');
    quiet.unmount();
    const active: CreationGuide = { ...initial, control: { ...initial.control!, status: 'active', version: 1 } };
    vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'ok', value: active })
      .mockResolvedValueOnce({ kind: 'failed' }).mockResolvedValue({ kind: 'ok', value: active });
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await screen.findByTestId('creation-guide-toggle');
    fireEvent.focus(window);
    await screen.findByText(/暂时无法确认作品已有内容/);
    fireEvent.click(screen.getByRole('button', { name: '重新核对起步状态' }));
    await screen.findByTestId('creation-guide-toggle');
    view.unmount();
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'unsupported' });
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
    await act(async () => {});
    expect(container.textContent).toBe('');
  });

  it('已存在旧稿且没有活跃引导时保持安静', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: { ...initial, eligible: false, phase: 'existing_work' } });
    const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    await act(async () => {});
    expect(container.textContent).toBe('');
  });

  it('草案入口绑定全书和具体提案，只有导航没有采用请求', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, phase: 'blueprint_review', control: { ...initial.control!, status: 'active', version: 1 },
      blueprint: { ...initial.blueprint, draft_id: 'proposal1' },
    } });
    const open = vi.fn();
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={open} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '查看蓝图草案' }));
    expect(open).toHaveBeenCalledWith({ scopeKey: 'book', draftId: 'proposal1' });
    expect(updateCreationGuide).not.toHaveBeenCalled();
  });

  it('整理资料绑定真实采用版本，但预填请求不包含保存授权', async () => {
    const value: CreationGuide = { ...initial, eligible: false, phase: 'materials_discussion',
      control: { ...initial.control!, status: 'active', version: 1 },
      blueprint: { ...initial.blueprint, adopted_revision_id: 'book-v1' } };
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'ok' });
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '整理资料清单' }));
    await waitFor(() => expect(updateCreationGuide).toHaveBeenCalledWith('alpha', expect.objectContaining({
      session_id: 's1', action: 'use_current_blueprint', expected_version: 1, book_revision_id: 'book-v1',
    })));
    await waitFor(() => expect(useAgentStore.getState().composerRequest?.text).toContain('先别保存'));
    expect(useAgentStore.getState().composerRequest?.text).toContain('【拟新增】');
    expect(useAgentStore.getState().composerRequest?.text).toContain('【未定】');
  });

  it('暂停只改变提示控制状态，结果未知先核对原操作', async () => {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
      ...initial, control: { ...initial.control!, version: 1, status: 'active' },
    } });
    vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'unknown' });
    vi.mocked(readGuideOperation).mockResolvedValue({ kind: 'ok', applied: true });
    render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '暂停起步引导' }));
    await screen.findByText(/暂时无法确认引导操作/);
    fireEvent.click(screen.getByRole('button', { name: '核对引导操作' }));
    await waitFor(() => expect(readGuideOperation).toHaveBeenCalled());
    expect(updateCreationGuide).toHaveBeenCalledTimes(1);
    expect(useAgentStore.getState().pending).toEqual({});
  });

  it('切项目后的迟到读取不出现，也不预填其他作品', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof readCreationGuide>>) => void;
    vi.mocked(readCreationGuide).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const view = render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'unsupported' });
    view.rerender(<CreationGuidance projectId="beta" sessionId="s2" onOpenBlueprint={vi.fn()} />);
    await act(async () => { resolve({ kind: 'ok', value: initial }); });
    expect(screen.queryByRole('button', { name: '梳理新作品' })).toBeNull();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
});

it('作者可以选定当前目标章，首章草案入口绑定该章而不是列表第一章', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, eligible: false, phase: 'chapter_planning',
    control: { ...initial.control!, status: 'active', version: 3 },
    chapter: { id: 'chosen', adopted_revision_id: null, alignment: 'empty', draft_id: 'chapter-proposal' },
  } });
  const open = vi.fn();
  render(<CreationGuidance projectId="alpha" sessionId="s1" currentChapterId="other"
    onOpenBlueprint={open} />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '查看首章蓝图草案' }));
  expect(open).toHaveBeenCalledWith({ scopeKey: 'chapter:chosen', draftId: 'chapter-proposal' });
  expect(screen.getByRole('button', { name: '选用当前目标章' })).toBeTruthy();
});

it('开篇准备就绪后交给原正文工作流，不直接发送或保存', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, eligible: false, phase: 'ready_to_write',
    control: { ...initial.control!, status: 'active', version: 3 },
    chapter: { id: 'chosen', adopted_revision_id: 'chapter-v1', alignment: 'adopted' },
  } });
  const draft = vi.fn();
  render(<CreationGuidance projectId="alpha" sessionId="s1" onRequestDraft={draft} />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '起草正文草稿' }));
  expect(draft).toHaveBeenCalledWith('chosen');
  expect(updateCreationGuide).not.toHaveBeenCalled();
});

describe('章节创作进度', () => {
  type Progress = NonNullable<NonNullable<CreationGuide['chapter']>['progress']>;
  function chapter(step: Progress['step'], status?: string, saved = false): CreationGuide {
    const review = step === 'review_chapter';
    return {
      ...initial, eligible: false, phase: review ? 'chapter_planning' : 'ready_to_write',
      control: { ...initial.control!, status: 'active', version: 3, target_chapter_id: 'chosen' },
      chapter: {
        id: 'chosen', title: '旧信', adopted_revision_id: 'chapter-v1', alignment: 'adopted',
        draft_id: review ? 'proposal' : null,
        progress: {
          version: 1, step, chapter_id: 'chosen', fingerprint: 'p1', alignment: 'adopted', blueprint_revision_id: 'chapter-v1',
          body: { state: saved ? 'present' : 'empty', revision_id: saved ? 'body1' : null, fingerprint: 'body' },
          plot: status ? { graph_id: 'plot1', revision: 2, status, confirmed: status !== 'review', route_id: 'route', audit_status: null } : null,
          draft: status === 'draft_ready' ? { state: 'staged', version: 1, fingerprint: 'draft' } : null,
        },
      },
    };
  }
  function setup(value: CreationGuide) {
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value });
    const navigation = { projectId: 'alpha', sessionId: 's1', task: vi.fn(), open: vi.fn(), workflow: vi.fn(), document: vi.fn() };
    const props = { projectId: 'alpha', replyTurnId: 't1', onOpenBlueprint: vi.fn(), onRequestDraft: vi.fn(), onRequestReview: vi.fn() };
    const show = (sessionId: string) => <ChapterActions.Provider value={navigation}>
      <CreationGuidance {...props} sessionId={sessionId} />
    </ChapterActions.Provider>;
    const view = render(show('s1'));
    return { ...props, ...navigation, switchSession: () => view.rerender(show('s2')) };
  }
  it('从具体章纲草案进入审阅，采用后只提供编排剧情的预填', async () => {
    const actions = setup(chapter('review_chapter'));
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(screen.getByRole('button', { name: '审阅本章蓝图' }));
    await waitFor(() => expect(actions.onOpenBlueprint).toHaveBeenCalledWith({ scopeKey: 'chapter:chosen', draftId: 'proposal' }));
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: chapter('plan_plot') });
    act(() => notifyChapterWorkflow('alpha', 'adoption', 'chosen'));
    const plan = await screen.findByRole('button', { name: '编排本章剧情图' });
    expect(screen.queryByRole('button', { name: '起草正文草稿' })).toBeNull();
    expect(actions.onRequestDraft).not.toHaveBeenCalled();
    fireEvent.click(plan);
    await waitFor(() => expect(actions.onRequestDraft).toHaveBeenCalledWith('chosen', '旧信'));
    expect(actions.task).not.toHaveBeenCalled();
    expect(updateCreationGuide).not.toHaveBeenCalled();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
  it.each([
    ['review_plot', 'review', '审阅剧情图'],
    ['draft_chapter', 'confirmed_pending', '查看起草进度'],
    ['draft_chapter', 'drafting', '查看起草进度'],
    ['review_consistency', 'draft_ready', '审阅正文草稿'],
  ] as const)('%s / %s 只定位本章当前剧情图，不代替作者确认或重复起草', async (step, status, label) => {
    const actions = setup(chapter(step, status, status === 'draft_ready'));
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    expect(actions.open).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: label }));
    await waitFor(() => expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'chosen', graphId: 'plot1' }));
    expect(actions.task).not.toHaveBeenCalled();
    expect(actions.onRequestDraft).not.toHaveBeenCalled();
    expect(actions.onRequestReview).not.toHaveBeenCalled();
    expect(updateCreationGuide).not.toHaveBeenCalled();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
  it('正文保存后只预填一致性检查，进度刷新不触发操作', async () => {
    const actions = setup(chapter('review_consistency', 'draft_ready'));
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: chapter('review_consistency', 'applied', true) });
    act(() => usePlotNavigation.getState().reload());
    const review = await screen.findByRole('button', { name: '只读检查一致性' });
    expect(actions.onRequestReview).not.toHaveBeenCalled();
    fireEvent.click(review);
    await waitFor(() => expect(actions.onRequestReview).toHaveBeenCalledWith('chosen', '旧信'));
    expect(actions.onRequestDraft).not.toHaveBeenCalled();
    expect(actions.open).not.toHaveBeenCalled();
    expect(updateCreationGuide).not.toHaveBeenCalled();
  });
  it('剧情图版本变化时放弃本次跳转，重新读取当前进度', async () => {
    const actions = setup(chapter('review_plot', 'review'));
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    const latest = chapter('review_plot', 'review');
    latest.chapter!.progress!.fingerprint = 'p2';
    vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: latest });
    fireEvent.click(screen.getByRole('button', { name: '审阅剧情图' }));
    await screen.findByText(/请核对最新进度/);
    expect(actions.open).not.toHaveBeenCalled();
  });
  it('外会话的剧情仅提示回原对话，不预填或打开其他对话的图', async () => {
    const value = chapter('review_plot');
    value.chapter!.progress!.plot = { status: 'other_session', confirmed: false };
    const actions = setup(value);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    expect(screen.getByText(/请回到原对话/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '审阅剧情图' })).toBeNull();
    expect(screen.queryByRole('button', { name: '起草正文草稿' })).toBeNull();
    expect(actions.open).not.toHaveBeenCalled();
    expect(actions.onRequestDraft).not.toHaveBeenCalled();
  });
  it('草稿不可核实时只定位剧情图，不声称草稿已可用或已保存正文', async () => {
    const value = chapter('review_consistency', 'draft_ready');
    value.chapter!.progress!.draft = null;
    const actions = setup(value);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(screen.getByRole('button', { name: '核对草稿状态' }));
    await waitFor(() => expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'chosen', graphId: 'plot1' }));
    expect(actions.onRequestReview).not.toHaveBeenCalled();
  });
  it('章节内容不可读取时不给出起草入口', async () => {
    const value = chapter('plan_plot');
    value.chapter!.progress!.body = { state: 'unavailable', revision_id: null, fingerprint: null };
    setup(value);
    fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    expect(screen.getByText(/暂时无法读取本章正文/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '编排本章剧情图' })).toBeNull();
    expect(screen.queryByRole('button', { name: '起草正文草稿' })).toBeNull();
  });
  it('本轮章节建议重核期间切换会话，不把预填转交给其他会话', async () => {
    const value = chapter('plan_plot');
    value.control!.status = 'idle';
    value.suggestion = { step: 'plan_plot', turn_id: 't1' };
    const actions = setup(value);
    const plan = await screen.findByRole('button', { name: '编排本章剧情图' });
    let finish!: () => void;
    vi.mocked(readCreationGuide).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ kind: 'ok', value });
    })).mockResolvedValue({ kind: 'ok', value: initial });
    fireEvent.click(plan);
    actions.switchSession();
    await act(async () => { finish(); });
    expect(actions.onRequestDraft).not.toHaveBeenCalled();
    expect(updateCreationGuide).not.toHaveBeenCalled();
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });
});

it('引导操作未知后，即使状态读取失败也保留核对入口', async () => {
  vi.mocked(readCreationGuide).mockResolvedValueOnce({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 1, status: 'active' },
  } }).mockResolvedValue({ kind: 'failed' });
  vi.mocked(updateCreationGuide).mockResolvedValue({ kind: 'unknown' });
  render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  fireEvent.click(await screen.findByTestId('creation-guide-toggle'));
    fireEvent.click(await screen.findByRole('button', { name: '暂停起步引导' }));
  await screen.findByRole('button', { name: '核对引导操作' });
  fireEvent.focus(window);
  await screen.findByText(/暂时无法确认作品已有内容/);
  expect(screen.getByRole('button', { name: '核对引导操作' })).toBeTruthy();
});

it('未启动引导的新作品和普通聊天不常驻起步广告', async () => {
  const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  await act(async () => {});
  expect(container.textContent).toBe('');
  expect(screen.queryByText(/有一个故事想法/)).toBeNull();
  expect(updateCreationGuide).not.toHaveBeenCalled();
});

it('主动进入起步后默认收起动作，只有作者展开才展示', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 1, status: 'active' },
  } });
  render(<CreationGuidance projectId="alpha" sessionId="s1" onOpenBlueprint={vi.fn()} />);
  const details = await screen.findByTestId('creation-guide-details');
  expect(details.hasAttribute('open')).toBe(false);
  expect(updateCreationGuide).not.toHaveBeenCalled();
  fireEvent.click(screen.getByTestId('creation-guide-toggle'));
  expect(details.hasAttribute('open')).toBe(true);
  expect(screen.getByRole('button', { name: '保存为蓝图草案' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '写全书大纲' })).toBeTruthy();
});

it('暂停引导后退出常驻区域，恢复入口留在显式命令里', async () => {
  vi.mocked(readCreationGuide).mockResolvedValue({ kind: 'ok', value: {
    ...initial, control: { ...initial.control!, version: 2, status: 'paused' },
  } });
  const { container } = render(<CreationGuidance projectId="alpha" sessionId="s1" />);
  await act(async () => {});
  expect(container.textContent).toBe('');
});
