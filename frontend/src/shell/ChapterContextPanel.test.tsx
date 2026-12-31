import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useAgentStore } from '../state/agent';
import { ChapterContextPanel } from './ChapterContextPanel';

const read = vi.hoisted(() => ({
  fetchChapters: vi.fn(), fetchEntity: vi.fn(), fetchCharacterProfile: vi.fn(), fetchRelationships: vi.fn(),
  fetchThreadPayoffStatus: vi.fn(), fetchThreadNodes: vi.fn(), fetchLatestNarrativeReviewReport: vi.fn(),
}));
const blueprint = vi.hoisted(() => ({
  fetchBlueprintCurrent: vi.fn(), fetchChapterCognitionGaps: vi.fn(), fetchLatestSeamReview: vi.fn(),
}));
const plot = vi.hoisted(() => ({ list: vi.fn(), read: vi.fn(), audit: vi.fn() }));
vi.mock('../services/story', async original => ({ ...await original<typeof import('../services/story')>(), ...read }));
vi.mock('../features/blueprint/services', async original => ({ ...await original<typeof import('../features/blueprint/services')>(), ...blueprint }));
vi.mock('../features/plot/services', () => ({ plotApi: () => plot }));

const actions = { onOpenDocument: vi.fn(), onOpenChat: vi.fn(), onOpenAppLink: vi.fn(), onOpenEntity: vi.fn() };
const page = { ...actions, projectId: 'island', activePath: '章节/2.md' };
const chapters = [1, 2, 3].map(n => ({
  project_id: 'island', id: 'c' + n, note_path: '章节/' + n + '.md', title: '第' + n + '章',
  current_revision_id: 'r' + n, contract: { summary: '第' + n + '章摘要' }, status: 'drafting',
  participant_entity_ids: ['lin', 'yan'], pov_entity_id: 'lin',
}));
const plan = (id: string) => ({
  kind: 'ok',
  value: {
    project_id: 'island', scope: { kind: 'chapter', chapter_id: id }, alignment: 'adopted', chapter_revision_id: id.replace('c', 'r'),
    content: {
      kind: 'chapter', title: '雾港', purpose: '拿到来信 ' + id, conflict_and_emotion: '暴雨将至', direction: '去码头',
      goals: [{ id: 'a', text: '辨认笔迹' }], references: [{ kind: 'entity', id: 'key' }],
      scene_beats: [{ id: 'blue', title: '蓝图开场', action: '拿起雨伞' }],
      participant_entity_ids: ['lin', 'yan'], pov_entity_id: 'lin', outline: [{ id: 'b', text: '出门' }],
      thread_plans: [{ thread_id: 'lost', note: '取信时揭示去向' }],
      continuity: { exit_state: { hook: '码头空无一人' }, entry_state: { location: '旅馆' } },
    },
    predecessor_handoff: { available: true, chapter_id: 'c1', chapter_title: '第1章', exit_state: { open_threads: ['谁拿走了钥匙'] } },
  },
});

beforeEach(() => {
  vi.resetAllMocks();
  useAgentStore.setState({ projectId: 'island', activeSessionId: null, homeDrafts: {}, composerRequest: null });
  read.fetchChapters.mockResolvedValue({ kind: 'ok', chapters });
  blueprint.fetchBlueprintCurrent.mockImplementation(async (_project: string, scope: string) => plan(scope.split(':')[1]));
  plot.list.mockResolvedValue([]);
  read.fetchEntity.mockImplementation(async (project: string, id: string) => ({
    kind: 'ok', entity: {
      id, project_id: project, name: id === 'lin' ? '林晚' : id === 'yan' ? '燕子' : '黄铜钥匙',
      kind: id === 'key' ? 'object' : 'character', status: 'active', summary: '旧船上的记忆',
    },
  }));
  read.fetchCharacterProfile.mockImplementation(async (_: string, id: string) => ({
    kind: 'ok', profile: { entity_id: id, profile: { goals: id === 'lin' ? '寻找父亲' : '守住渡口' } },
  }));
  read.fetchRelationships.mockResolvedValue({ kind: 'ok', relationships: [
    { project_id: 'island', source_entity_id: 'lin', target_entity_id: 'yan', relation_type: 'friend', status: 'active' },
  ] });
  read.fetchThreadPayoffStatus.mockResolvedValue({ kind: 'ok', status: { project_id: 'island', chapter_id: 'c2', items: [
    { thread_id: 'lost', title: '渡船失踪', status: 'open', urgency_status: 'approaching' },
    { thread_id: 'other', title: '无关伏笔', status: 'open', urgency_status: 'on_track' },
  ] } });
  read.fetchThreadNodes.mockResolvedValue({ kind: 'ok', nodes: [
    { project_id: 'island', thread_id: 'lost', stage: 'plant', occurrence: 'occurred', note: '码头遗落的票根' },
    { project_id: 'other', thread_id: 'lost', stage: 'payoff', occurrence: 'occurred', note: '其他作品的节点' },
  ] });
  read.fetchLatestNarrativeReviewReport.mockResolvedValue({ kind: 'ok', projection: { chapter: { id: 'c2' },
    run: { status: 'succeeded' }, goal_report: { chapter_id: 'c2', chapter_revision_id: 'r2', freshness: { state: 'fresh' } },
    findings: [{ message: '钥匙材质前后不一' }] } });
  blueprint.fetchLatestSeamReview.mockResolvedValue({ kind: 'ok', value: { seam_review: {
    chapter_id: 'c2', prev_chapter_id: 'c1', chapter_revision_id: 'r2', freshness: { state: 'fresh' },
    findings: [{ message: '两章的时间不衔接', waived: false }, { message: '有意留白', waived: true }],
  } } });
  blueprint.fetchChapterCognitionGaps.mockResolvedValue({ kind: 'ok', value: { project_id: 'island', chapter_id: 'c2',
    items: [{ has_gap: true, record_label: '假信', hints: [{ entity_name: '林晚', stance_label: '不知情' }] }] } });
});

function expand(name: string) {
  const toggle = screen.getByRole('button', { name });
  if (toggle.getAttribute('aria-expanded') === 'false') fireEvent.click(toggle);
  return document.getElementById(toggle.getAttribute('aria-controls')!)!;
}

describe('本章', () => {
  it('reads legacy string goals from the chapter contract when the blueprint returns no valid goals', async () => {
    const goals = ['让林照发现船票的日期异常，决定追查寄信人。', '保留灯塔熄灭的原因，留给下一章揭晓。'];
    const summary = '林照乘船穿过雾港，意外发现了明天的船票。';
    read.fetchChapters.mockResolvedValueOnce({ kind: 'ok', chapters: [{ ...chapters[1], contract: { goals, summary } }] });
    blueprint.fetchBlueprintCurrent.mockResolvedValueOnce({
      kind: 'ok', value: { project_id: 'island', scope: { kind: 'chapter', chapter_id: 'c2' },
        alignment: 'empty', chapter_revision_id: 'r2', diagnostics: [{ code: 'invalid_goal', index: 0 }],
        content: { kind: 'chapter', title: '夜航船', purpose: '', goals: [], direction: '', outline: [],
          conflict_and_emotion: '', author_notes: '', references: [], thread_plans: [] } },
    });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText(summary);
    const goalGroup = expand('本章目标');
    for (const text of goals) expect(goalGroup.textContent).toContain(text);
    fireEvent.click(screen.getByRole('button', { name: '引用本章目标' }));
    for (const text of goals) expect(useAgentStore.getState().composerRequest?.text).toContain(text);
  });

  it('preserves a mixed contract without displaying the same goal twice', async () => {
    const goals = [{ id: 'a', text: '辨认笔迹' }, '夜里找人问路', null];
    read.fetchChapters.mockResolvedValueOnce({ kind: 'ok', chapters: [{ ...chapters[1], contract: { goals } }] });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    const goalGroup = expand('本章目标');
    expect(goalGroup.textContent).toContain('夜里找人问路');
    expect(within(goalGroup).getAllByText('辨认笔迹')).toHaveLength(1);
  });

  it('shows the saved plan and loads related material, threads, handoff and existing checks on demand', async () => {
    render(<ChapterContextPanel {...page} />);
    expect(await screen.findByText('拿到来信 c2')).toBeTruthy();
    const goals = expand('本章目标');
    for (const text of ['暴雨将至', '辨认笔迹', '码头空无一人', '出门']) expect(goals.textContent).toContain(text);
    expect(expand('场景进度').textContent).toContain('蓝图开场');
    expect(read.fetchCharacterProfile).not.toHaveBeenCalled();
    const cast = expand('出场人物');
    await waitFor(() => expect(cast.textContent).toContain('寻找父亲'));
    expect(cast.textContent).toContain('朋友');
    fireEvent.click(within(cast).getByRole('button', { name: /林晚/ }));
    expect(actions.onOpenEntity).toHaveBeenCalledWith('lin');
    const world = expand('相关设定');
    await waitFor(() => expect(world.textContent).toContain('黄铜钥匙'));
    expect(world.textContent).toContain('旅馆');
    const threads = expand('伏笔追踪');
    await waitFor(() => expect(threads.textContent).toContain('渡船失踪'));
    expect(threads.textContent).toContain('取信时揭示去向');
    expect(threads.textContent).toContain('已埋');
    expect(threads.textContent).toContain('码头遗落的票根');
    expect(threads.textContent).not.toContain('其他作品的节点');
    expect(read.fetchThreadNodes).toHaveBeenCalledTimes(1);
    expect(threads.textContent).not.toContain('无关伏笔');
    const previous = expand('前文衔接');
    expect(previous.textContent).toContain('第1章摘要');
    expect(previous.textContent).toContain('谁拿走了钥匙');
    const checks = expand('一致性检查');
    await waitFor(() => expect(checks.textContent).toContain('两章的时间不衔接'));
    expect(checks.textContent).toContain('假信');
    expect(checks.textContent).toContain('钥匙材质前后不一');
    expect(checks.textContent).not.toContain('有意留白');
    expect(actions.onOpenChat).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '打开本章蓝图' }));
    expect(actions.onOpenAppLink).toHaveBeenCalledWith({ kind: 'blueprint-chapter', chapterId: 'c2', tab: 'plan' });
  });

  it('orders scenes by the selected route and jumps to the right graph node without confirming it', async () => {
    plot.list.mockResolvedValue([{ id: 'g1', status: 'review' }]);
    plot.read.mockResolvedValue({ project_id: 'island', chapter_id: 'c2', id: 'g1', status: 'review',
      title: '雨夜', selected_route_id: 'go', routes: [{ id: 'go', title: '出发', node_ids: ['a', 'b'] }],
      nodes: [{ id: 'b', title: '敲门' }, { id: 'a', title: '登船' }, { id: 'x', title: '另一条线' }], issues: [] });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    const scenes = expand('场景进度');
    await waitFor(() => expect(scenes.textContent).toContain('登船'));
    expect(scenes.textContent!.indexOf('登船')).toBeLessThan(scenes.textContent!.indexOf('敲门'));
    expect(scenes.textContent).not.toContain('另一条线');
    expect(scenes.textContent).toContain('待审阅');
    expect(scenes.querySelector('[aria-current="step"]')).toBeNull();
    fireEvent.click(within(scenes).getByRole('button', { name: '定位到第 1 场' }));
    expect(scenes.querySelector('[aria-current="step"]')?.textContent).toContain('登船');
    expect(scenes.textContent).toContain('下一场');
    expect(actions.onOpenAppLink).not.toHaveBeenCalled();
    fireEvent.click(within(scenes).getByRole('button', { name: /敲门/ }));
    expect(actions.onOpenAppLink).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c2', graphId: 'g1', nodeId: 'b' });
  });

  it('pins the chapter by ID, returns to its original path and follows the editor again', async () => {
    const view = render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    fireEvent.click(screen.getByRole('button', { name: '固定本章' }));
    view.rerender(<ChapterContextPanel {...page} activePath="章节/3.md" />);
    fireEvent.click(screen.getByRole('button', { name: '返回原文' }));
    expect(actions.onOpenDocument).toHaveBeenCalledWith('章节/2.md');
    fireEvent.click(screen.getByRole('button', { name: '跟随文稿' }));
    expect(await screen.findByText('拿到来信 c3')).toBeTruthy();
    expect(screen.queryByText('拿到来信 c2')).toBeNull();
  });

  it('does not load background panels, pick the first chapter on its own, or apply a late result to a new project', async () => {
    const view = render(<ChapterContextPanel {...page} visible={false} />);
    expect(read.fetchChapters).not.toHaveBeenCalled();
    view.rerender(<ChapterContextPanel {...page} activePath="人物/林晚.md" />);
    await screen.findByText(/当前文稿未关联章节/);
    expect(blueprint.fetchBlueprintCurrent).not.toHaveBeenCalled();
    let finish!: (data: ReturnType<typeof plan>) => void;
    blueprint.fetchBlueprintCurrent.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    view.rerender(<ChapterContextPanel {...page} />);
    await waitFor(() => expect(blueprint.fetchBlueprintCurrent).toHaveBeenCalled());
    view.rerender(<ChapterContextPanel {...page} projectId="another" />);
    await screen.findByText(/还没有章节/);
    await act(async () => finish(plan('c2')));
    expect(screen.queryByText('拿到来信 c2')).toBeNull();
    expect(screen.queryByText('第2章')).toBeNull();
  });

  it('quotes only by request, keeps existing text and never starts a turn', async () => {
    useAgentStore.setState({ homeDrafts: { island: '已有想法' } });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    const before = useAgentStore.getState();
    expect(before.composerRequest).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '引用到对话' }));
    const after = useAgentStore.getState();
    expect(after.homeDrafts.island).toBe('已有想法');
    expect(after.composerRequest).toMatchObject({ targetSessionId: null, preserveDraft: true });
    expect(after.composerRequest?.text).toContain('第2章');
    expect(after.composerRequest?.text).toContain('拿到来信 c2');
    expect(after.composerRequest?.text).toContain('去码头');
    expect(after.submitting).toBe(before.submitting);
    expect(actions.onOpenChat).toHaveBeenCalledOnce();
  });

  it('only reads the current plot audit on demand and links issues to their source nodes', async () => {
    plot.list.mockResolvedValue([{ id: 'g1', status: 'review' }]);
    plot.read.mockResolvedValue({ project_id: 'island', chapter_id: 'c2', id: 'g1', status: 'review',
      title: '雨夜', selected_route_id: 'go', routes: [{ id: 'go', title: '出发', node_ids: ['a'] }],
      nodes: [{ id: 'a', title: '登船' }], issues: [], revision: 3, audit_id: 'audit1', audit_status: 'completed' });
    plot.audit.mockResolvedValue({ id: 'audit1', graph_id: 'g1', status: 'completed', revision: 3,
      issues: [{ node_id: 'a', role: 'continuity', message: '未过午夜，天却亮了' }] });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    expect(plot.audit).not.toHaveBeenCalled();
    const checks = expand('一致性检查');
    await waitFor(() => expect(checks.textContent).toContain('未过午夜，天却亮了'));
    fireEvent.click(within(checks).getByRole('button', { name: /登船/ }));
    expect(actions.onOpenAppLink).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c2', graphId: 'g1', nodeId: 'a' });
  });

  it('does not mix a stale blueprint revision into the current chapter', async () => {
    const stale = plan('c2');
    stale.value.chapter_revision_id = 'old';
    blueprint.fetchBlueprintCurrent.mockResolvedValueOnce(stale);
    render(<ChapterContextPanel {...page} />);
    await screen.findByText(/蓝图与正文版本不一致/);
    expect(screen.queryByText('拿到来信 c2')).toBeNull();
    expect(screen.queryByText('蓝图开场')).toBeNull();
  });

  it('keeps the chosen sections and pin across tab changes, but pauses reads and blocks group-chat quoting', async () => {
    const view = render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    fireEvent.click(screen.getByRole('button', { name: '固定本章' }));
    expand('前文衔接');
    view.rerender(<ChapterContextPanel {...page} visible={false} />);
    expect(read.fetchChapters).toHaveBeenCalledTimes(1);
    view.rerender(<ChapterContextPanel {...page} activePath="章节/3.md" groupChatActive />);
    await screen.findByText('拿到来信 c2');
    expect(screen.getByRole('button', { name: '前文衔接' }).getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByRole('button', { name: '引用到对话' }).hasAttribute('disabled')).toBe(true);
    expect(actions.onOpenChat).not.toHaveBeenCalled();
  });

  it('identifies an unresolved audit and unverified seam without showing their findings', async () => {
    read.fetchLatestNarrativeReviewReport.mockResolvedValueOnce({ kind: 'ok', projection: {
      chapter: { id: 'c2' }, run: { status: 'outcome_unknown' }, findings: [{ message: '未知结果' }],
    } });
    blueprint.fetchLatestSeamReview.mockResolvedValueOnce({ kind: 'ok', value: { seam_review: {
      chapter_id: 'c2', prev_chapter_id: 'c1', chapter_revision_id: 'r2', freshness: { state: 'unverified' },
      findings: [{ message: '未验证的判断' }],
    } } });
    render(<ChapterContextPanel {...page} />);
    await screen.findByText('拿到来信 c2');
    const checks = expand('一致性检查');
    await waitFor(() => expect(checks.textContent).toContain('结果待核对'));
    expect(checks.textContent).not.toContain('未知结果');
    expect(checks.textContent).not.toContain('未验证的判断');
  });

  it('keeps a failed source visibly unavailable, rejects mismatched scope and retries', async () => {
    blueprint.fetchBlueprintCurrent.mockResolvedValueOnce(plan('c3'));
    render(<ChapterContextPanel {...page} />);
    expect(await screen.findByText(/本章蓝图读取失败/)).toBeTruthy();
    expect(screen.queryByText('拿到来信 c3')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '刷新本章' }));
    expect(await screen.findByText('拿到来信 c2')).toBeTruthy();
    blueprint.fetchLatestSeamReview.mockRejectedValueOnce(new Error('offline'));
    read.fetchLatestNarrativeReviewReport.mockResolvedValueOnce({kind: 'ok', projection: { chapter: { id: 'c2' },
      run: { status: 'succeeded' }, base_revision_id: 'r1', findings: [{ message: '旧版本的结论' }] } });
    const checks = expand('一致性检查');
    await waitFor(() => expect(checks.textContent).toContain('衔接检查读取失败'));
    expect(checks.textContent).toContain('已过期');
    expect(checks.textContent).not.toContain('旧版本的结论');
    expect(checks.textContent).toContain('假信');
  });
});
