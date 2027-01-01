import { act, fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { usePlotNavigation } from '../plotNavigation';
import { useAgentStore } from '../../state/agent';
import { fetchChapters } from '../../services/story';
import { useTreeStore } from '../../state/tree';
import { invalidateChapterReadByPath, useChapterReadVersions } from '../../state/chapterReadVersions';
import type { PlotWorkspaceProps } from './types';
import { ChapterActions } from '../chapters/ChapterActions';
import { PlotModule } from './PlotModule';

vi.mock('../../services/story', () => ({
  fetchChapters: vi.fn(async () => ({ kind: 'ok', chapters: [
    { project_id: 'p', id: 'a', title: '初见' }, { project_id: 'p', id: 'b', title: '重逢' },
  ] })),
}));
vi.mock('./PlotWorkspace', () => ({
  PlotWorkspace: ({ chapterId, target, onPrompt, onPlan, onNavigate, chapterControls, onPrefillTeam, onTrial, refreshToken }: PlotWorkspaceProps) => <>
    <span data-testid="refresh">{refreshToken}</span>
    {chapterControls}
    <button onClick={() => onPrefillTeam?.('分别推演', { graph_id: 'g', revision: 2, route_id: 'r', node_ids: ['a'] })}>请团队</button>
    <button onClick={() => onTrial?.('只试写这一场')}>试写片段</button>
    <button onClick={onPlan}>请助手编排</button>
    <button onClick={() => onNavigate?.({ chapterId: 'b', graphId: 'gb', nodeId: 'start' })}>切章</button>
    <button onClick={() => onNavigate?.({ chapterId: 'b', graphId: '', plan: true })}>编排下章</button>
    <button onClick={() => onPrompt('重推', { graph_id: 'g', revision: 3, node_ids: ['n'] })}>
      {[chapterId, target?.graphId, target?.nodeId].join('/')}
    </button></>,
}));
it('独立打开剧情图会登记本项目的章节路径，异项目同名路径不触发保存通知', async () => {
  useChapterReadVersions.getState().reset();
  vi.mocked(fetchChapters).mockResolvedValueOnce({kind:'ok', chapters:[
    {project_id:'p', id:'a', note_path:'章/一.md'},
    {project_id:'p', id:'b', note_path:'章/二.md'},
    {project_id:'foreign', id:'c', note_path:'别书/一.md'},
  ]} as never);
  render(<PlotModule projectId="p" sessionId="paths" />);
  await screen.findByText('请助手编排');
  expect(invalidateChapterReadByPath('p', '章/二.md')).toBe(true);
  expect(invalidateChapterReadByPath('foreign', '章/二.md')).toBe(false);
  expect(invalidateChapterReadByPath('p', '别书/一.md')).toBe(false);
  expect(useChapterReadVersions.getState().epochFor({projectId:'p', chapterId:'b'})).toBe(1);
});

it('章序变化只重读一次承接，其他项目及不改变章节的文件变动不会刷新剧情图', async () => {
  const a = {project_id:'p', id:'a', title:'初见', note_path:'章/一.md'};
  const b = {project_id:'p', id:'b', title:'重逢', note_path:'章/二.md'};
  const c = {project_id:'p', id:'c', title:'离别', note_path:'章/三.md'};
  vi.mocked(fetchChapters).mockClear()
    .mockResolvedValueOnce({kind:'ok', chapters:[a,b,c]} as never)
    .mockResolvedValueOnce({kind:'ok', chapters:[a,b,c]} as never)
    .mockResolvedValueOnce({kind:'ok', chapters:[c,a,b]} as never);
  useTreeStore.setState({projectId:'other', mutationEpoch:5});
  render(<PlotModule projectId="p" sessionId="tree" />);
  const value = await screen.findByTestId('refresh');
  const before = Number(value.textContent);
  act(() => useTreeStore.setState({mutationEpoch:6}));
  expect(fetchChapters).toHaveBeenCalledTimes(1);
  act(() => useTreeStore.setState({projectId:'p'}));
  await act(async () => { useTreeStore.setState({mutationEpoch:7}); });
  expect(value.textContent).toBe(String(before));
  await act(async () => { useTreeStore.setState({mutationEpoch:8}); });
  expect(value.textContent).toBe(String(before + 1));
  expect(screen.getByText('a//')).toBeTruthy();
  expect(fetchChapters).toHaveBeenCalledTimes(3);
});
it('团队邀请只进目标章节预填。试写不会复用邀请或原图编辑权限', async () => {
  const agent = useAgentStore.getState();
  agent.setWorkflow('continue_chapter');
  const open = vi.fn();
  usePlotNavigation.getState().attach({ projectId: 'p', sessionId: 'team', chapterId: 'a' });
  render(<PlotModule projectId="p" sessionId="team" onOpenChat={open} />);
  fireEvent.click(await screen.findByText('请团队'));
  expect(useAgentStore.getState().composerRequest).toMatchObject({
    text: '分别推演', targetSessionId: 'team', blueprintTarget: { projectId: 'p', chapter: { id: 'a' } },
    creativeTeam: { independent_branches: true, graph_ref: { graph_id: 'g', revision: 2, node_ids: ['a'] } },
  });
  expect(usePlotNavigation.getState().attachment).toBeNull();
  expect(useAgentStore.getState().workflow).toBe('');
  agent.setDraft('team', '');
  fireEvent.click(await screen.findByText('试写片段'));
  expect(useAgentStore.getState().composerRequest?.creativeTeam).toBeUndefined();
  expect(open).toHaveBeenCalledTimes(2);
});
vi.mock('./PlotBatchPanel', () => ({ PlotBatchPanel: () => <p>连写队列</p> }));

it('offers an empty project a direct path to documents', async () => {
  vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [] });
  const open = vi.fn();
  render(<PlotModule projectId="empty" sessionId={null} onOpenDocuments={open} />);
  fireEvent.click(await screen.findByRole('button', { name: '打开文稿' }));
  expect(open).toHaveBeenCalledOnce();
  expect(screen.queryByText('暂无章节')).toBeNull();
});

it('空白剧情图沿用建章对话框，取消后不创建也不跳转', async () => {
  vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [] });
  const actions = { projectId: 'empty', sessionId: null, task: vi.fn(), workflow: vi.fn(), open: vi.fn(), document: vi.fn() };
  render(<ChapterActions.Provider value={actions}><PlotModule projectId="empty" sessionId={null} /></ChapterActions.Provider>);
  expect(await screen.findByRole('region', { name: '剧情图起步提示' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '新建章节' }));
  expect(screen.getByRole('dialog', { name: '新建章节' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '取消' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(actions.document).not.toHaveBeenCalled();
  expect(actions.task).not.toHaveBeenCalled();
});

it('从文稿打开图而尚无任务时也能按章请助手编排', async () => {
  const actions = { projectId: 'p', sessionId: null, task: vi.fn(), workflow: vi.fn(), open: vi.fn(), document: vi.fn() };
  usePlotNavigation.getState().focus({ projectId: 'p', sessionId: null, chapterId: 'b', graphId: '' });
  render(<ChapterActions.Provider value={actions}><PlotModule projectId="p" sessionId={null} /></ChapterActions.Provider>);
  await screen.findAllByText('重逢');
  fireEvent.click(screen.getByText('请助手编排'));
  expect(actions.task).toHaveBeenCalledWith(expect.objectContaining({
    chapterId: 'b', title: '重逢', text: expect.stringContaining('编排剧情图'), planPlot: true,
  }));
});

it('显式章节目标和未发输入不能被另一章的重推覆盖', async () => {
  const session = 'busy';
  useAgentStore.setState({ composerTargets: { busy: { projectId: 'p', target: { kind: 'chapter', id: 'a', label: '初见' } } } });
  useAgentStore.getState().setDraft(session, '仅改第一章');
  usePlotNavigation.getState().focus({ projectId: 'p', sessionId: session, chapterId: 'b', graphId: 'gb' });
  render(<PlotModule projectId="p" sessionId={session} />);
  fireEvent.click(await screen.findByRole('button', { name: 'b/gb/' }));
  expect(useAgentStore.getState().drafts.busy).toBe('仅改第一章');
  expect(screen.getByRole('alert').textContent).toMatch(/未发送/);
});

it('画布切章只定位，编排下一章保留作者输入并绑定下一章等待发送', async () => {
  const open = vi.fn();
  useAgentStore.getState().setDraft('p8', '作者批注');
  render(<PlotModule projectId="p" sessionId="p8" onOpenChat={open} />);
  fireEvent.click(await screen.findByText('切章'));
  expect(usePlotNavigation.getState().target).toMatchObject({ chapterId: 'b', graphId: 'gb', nodeId: 'start' });
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('编排下章'));
  expect(usePlotNavigation.getState().attachment).toEqual({ projectId: 'p', sessionId: 'p8', chapterId: 'b', chapterTitle: '重逢' });
  expect(useAgentStore.getState().drafts.p8).toMatch(/^作者批注\n\n.*《重逢》/);
  expect(open).toHaveBeenCalledOnce();
});

it('已有上一章未发出的重推引用时不混入下章请求', async () => {
  const open = vi.fn();
  const original = { projectId: 'p', sessionId: 'pin', chapterId: 'a', ref: { graph_id: 'ga', revision: 5, node_ids: ['s1'] } };
  usePlotNavigation.getState().attach(original);
  useAgentStore.getState().setDraft('pin', '仅重推首场');
  render(<PlotModule projectId="p" sessionId="pin" onOpenChat={open} />);
  fireEvent.click(await screen.findByText('切章'));
  fireEvent.click(screen.getByText('编排下章'));
  expect(usePlotNavigation.getState().attachment).toEqual(original);
  expect(useAgentStore.getState().drafts.pin).toBe('仅重推首场');
  expect(screen.getByText(/未发送的章节引用/)).toBeTruthy();
});

it('only prefills the selected chapter for the author to review', async () => {
  const open = vi.fn();
  render(<PlotModule projectId="p" sessionId="planning" onOpenChat={open} />);
  fireEvent.click(await screen.findByText('请助手编排'));
  expect(open).toHaveBeenCalledOnce();
  expect(usePlotNavigation.getState().attachment).toEqual({ projectId: 'p', sessionId: 'planning', chapterId: 'a', chapterTitle: '初见' });
  expect(useAgentStore.getState().drafts.planning).toContain('《初见》');
});

it('opens a chapter without blueprint navigation and isolates selected targets by session', async () => {
  usePlotNavigation.getState().focus({ projectId: 'p', sessionId: 's', chapterId: 'b', graphId: 'g', nodeId: 'n' });
  useAgentStore.getState().setDraft('s', '保留');
  const { rerender } = render(<PlotModule projectId="p" sessionId="s" />);
  const node = await screen.findByRole('button', { name: 'b/g/n' });
  expect(screen.queryByText('连写队列')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '连写' }));
  expect(screen.getByText('连写队列')).toBeTruthy();
  fireEvent.click(node);
  expect(usePlotNavigation.getState().attachment).toMatchObject({ sessionId: 's', chapterId: 'b', chapterTitle: '重逢', ref: { revision: 3 } });
  expect(useAgentStore.getState().drafts.s).toBe('保留\n\n重推');
  rerender(<PlotModule projectId="p" sessionId="other" />);
  expect(await screen.findByText('a//')).toBeTruthy();
  expect(screen.queryByText('连写队列')).toBeNull();
  act(() => usePlotNavigation.getState().focus({ projectId: 'p', sessionId: 'other', chapterId: 'a', graphId: 'g2' }));
  expect(await screen.findByText('a/g2/')).toBeTruthy();
});

it('从回执查看暂停的连写直接展开队列，收起后可重复进入', async () => {
  const show = () => usePlotNavigation.getState().focus({projectId:'p',sessionId:'queue',chapterId:'b',graphId:'',batch:true});
  show();
  render(<PlotModule projectId="p" sessionId="queue" />);
  await screen.findByText('请助手编排');
  expect(screen.queryByText('连写队列')).toBeTruthy();
  fireEvent.click(screen.getByText('连写'));
  expect(screen.queryByText('连写队列')).toBeNull();
  act(show);
  expect(screen.getByText('连写队列')).toBeTruthy();
});

it('从另一章的画布请求编排走本章任务，避免把新要求拼进旧对话', async () => {
  const task = vi.fn();
  const actions = { projectId:'p', sessionId:'orig', task, workflow:vi.fn(),open:vi.fn(),document:vi.fn() };
  useAgentStore.setState({ sessions:[{id:'orig', chapter_id:'a', project_id:'p'} as never], drafts:{ orig:'第一章意见' } });
  usePlotNavigation.getState().focus({projectId:'p',sessionId:'orig',chapterId:'b',graphId:''});
  render(<ChapterActions.Provider value={actions}><PlotModule projectId="p" sessionId="orig" /></ChapterActions.Provider>);
  await screen.findAllByText('重逢');
  fireEvent.click(screen.getByText('请助手编排'));
  expect(task).toHaveBeenCalledWith(expect.objectContaining({ chapterId:'b', title:'重逢', planPlot:true }));
  expect(useAgentStore.getState().drafts.orig).toBe('第一章意见');
});

it('本章已有未发送的输入时，同章编排也必须走预填确认', async () => {
  const task = vi.fn();
  const actions = { projectId:'p', sessionId:'local', task, workflow:vi.fn(),open:vi.fn(),document:vi.fn() };
  useAgentStore.setState({ sessions:[{id:'local', chapter_id:'a', project_id:'p'} as never], drafts:{ local:'这段只用来讨论' } });
  usePlotNavigation.getState().focus({projectId:'p',sessionId:'local',chapterId:'a',graphId:''});
  render(<ChapterActions.Provider value={actions}><PlotModule projectId="p" sessionId="local" /></ChapterActions.Provider>);
  await screen.findAllByText('初见');
  fireEvent.click(screen.getByText('请助手编排'));
  expect(task).toHaveBeenCalledWith(expect.objectContaining({ chapterId:'a', planPlot:true }));
  expect(useAgentStore.getState().drafts.local).toBe('这段只用来讨论');
});
