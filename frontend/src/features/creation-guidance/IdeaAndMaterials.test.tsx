import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AnswerFooter } from '../agent/timeline/AnswerCard';
import { OutlineDraft } from '../blueprint/OutlineDraft';
import { ChapterActions } from '../chapters/ChapterActions';
import { fetchMaterialLibrary } from '../../services/storyMaterials';
import { useAgentStore } from '../../state/agent';
import { useCreativeHandoff } from '../../state/creativeHandoff';
import { readCreationGuide, type CreationGuide } from './service';

vi.mock('../../services/storyMaterials', () => ({ fetchMaterialLibrary: vi.fn() }));
vi.mock('./service', async original => ({
  ...await original<typeof import('./service')>(), readCreationGuide: vi.fn(),
}));

const actions = { projectId: 'p', sessionId: 's', task: vi.fn(), openBookTask: vi.fn(), open: vi.fn(), workflow: vi.fn(), document: vi.fn() };
const prompt = '根据当前采用的全书蓝图（版本 v1），先核对已有资料，再列出开篇需要的最小资料清单。';
const text = '【已有】阿宁｜请核对籍贯\n【拟新增】河神庙｜第一章场景\n【未定】守夜人｜也许是主角的父亲';
function answer(source = text, question = prompt) {
  return render(<ChapterActions.Provider value={actions}>
    <AnswerFooter projectId="p" sessionId="s" turnId="turn" prompt={question} text={source} attemptId={null}
      initialFeedback={null} sources={[]} canFollowUp canRegenerate={false} onRegenerate={vi.fn()} onOpenAppLink={actions.open} />
  </ChapterActions.Provider>);
}
function guide(version: string) {
  return { kind: 'ok' as const, value: { blueprint: { adopted_revision_id: version } } as CreationGuide };
}
beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  useCreativeHandoff.setState({ pending: null });
  vi.mocked(readCreationGuide).mockResolvedValue(guide('v1'));
  vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'ok', page: {
    items: [{ id: 'hero', revision_id: 'hero-v1', name: '顾宁', aliases: ['阿宁'], status: 'active', summary: '矿工',
      kind: 'character', type_id: 'people', type_label: '人物', base_kind: 'character', tags: [], highlight_order: null,
      display_fields: [], preference_revision_id: '', updated_at: '' }],
    collection_revision_id: 'library1', limit: 50, offset: 0, type_counts: {}, has_more: false, total: 1,
  } });
});

it('灵感原句直接送起步对话，不动大纲', () => {
  const change = vi.fn();
  render(<ChapterActions.Provider value={actions}>
    <OutlineDraft projectId="p" sessionId="s" value={'> 一座没有桥的城。'} ideas mode="list" onChange={change} onMode={vi.fn()} organizing={false} />
  </ChapterActions.Provider>);
  fireEvent.click(screen.getByRole('button', { name: '从这个点子开始' }));
  expect(actions.openBookTask).toHaveBeenCalledWith(expect.objectContaining({
    text: expect.stringContaining('「一座没有桥的城。」'), readOnly: true,
    origin: expect.objectContaining({ kind: 'idea', text: '一座没有桥的城。' }),
  }));
  expect(change).not.toHaveBeenCalled();
});

it('返回灵感只定位原句，不把同一条素材再次带入随手记', () => {
  useCreativeHandoff.setState({ pending: { kind: 'idea', projectId: 'p', sessionId: 's', text: '回到这里', locateOnly: true } });
  render(<OutlineDraft projectId="p" sessionId="s" value={'> 第一条\n\n> 回到这里'} ideas mode="list" onChange={vi.fn()} onMode={vi.fn()} organizing={false} />);
  expect(document.activeElement).toBe(screen.getByText('回到这里'));
  expect((screen.getByLabelText('随手记') as HTMLTextAreaElement).value).toBe('');
  expect(useCreativeHandoff.getState().pending).toBeNull();
});

it('从回答带入作者选定的原句，保留回到对话的入口', () => {
  answer('风声停了。还有一段。', '一起想想');
  fireEvent.click(screen.getByRole('button', { name: '带到蓝图' }));
  fireEvent.change(screen.getByLabelText('带入的原句'), { target: { value: '风声停了。' } });
  fireEvent.click(screen.getByRole('button', { name: '从这个点子开始' }));
  expect(actions.openBookTask).toHaveBeenCalledWith(expect.objectContaining({
    text: expect.stringContaining('「风声停了。」'),
    origin: expect.objectContaining({ kind: 'answer', sessionId: 's', text: '风声停了。' }),
  }));
  expect(fetchMaterialLibrary).not.toHaveBeenCalled();
});

it('资料清单按真实资料别名核对，作者只交选中项，未定和暂缓项保留', async () => {
  answer();
  expect(fetchMaterialLibrary).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '核对资料清单' }));
  expect((await screen.findByRole('button', { name: '请助手拟资料提案' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(await screen.findByRole('checkbox', { name: /已有.*阿宁/ }));
  expect(screen.getByText(/顾宁/)).toBeTruthy();
  expect(screen.getByRole('checkbox', { name: /未定.*守夜人/ })).toBeTruthy();
  expect(screen.getByRole('checkbox', { name: /拟新增.*河神庙/ })).toBeTruthy();
  expect(actions.openBookTask).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '请助手拟资料提案' }));
  await waitFor(() => expect(actions.openBookTask).toHaveBeenCalledTimes(1));
  const task = actions.openBookTask.mock.calls[0][0];
  expect(task.candidateOnly).toBe(true);
  expect(task.text).toContain('hero-v1');
  expect(task.text).toContain('请核对籍贯');
  expect(task.text).not.toContain('守夜人');
  expect(task.text).not.toContain('河神庙');
  expect(screen.getAllByRole('checkbox')).toHaveLength(3);
  expect(useAgentStore.getState().pending).toEqual({});
});

it('蓝图设定被误标为已有时，核对前标明待核实，核对后指出改列未定的数量', async () => {
  answer('【已有】阿宁｜别名已建档\n- 【已有】灯塔｜仅见于蓝图\n- 【已有】渡船｜仅见于蓝图\n【未定】船票｜待讨论');
  expect(screen.getByText(/「已有」尚未核对/)).toBeTruthy();
  expect(fetchMaterialLibrary).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '核对资料清单' }));
  expect(await screen.findByText(/2 项.*「已有」.*改列为「未定」/)).toBeTruthy();
  expect(screen.queryByText(/「已有」尚未核对/)).toBeNull();
  expect(screen.getByRole('checkbox', { name: /已有.*阿宁/ })).toBeTruthy();
  expect(screen.getByRole('checkbox', { name: /未定.*灯塔/ })).toBeTruthy();
  expect(screen.getAllByRole('checkbox', { checked: false })).toHaveLength(4);
  expect(actions.openBookTask).not.toHaveBeenCalled();
});

it('已核对的资料被改名后，须重新勾选，不能把同名项直接当成新建', async () => {
  answer();
  fireEvent.click(screen.getByRole('button', { name: '核对资料清单' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: /已有.*阿宁/ }));
  vi.mocked(fetchMaterialLibrary).mockResolvedValueOnce({ kind: 'ok', page: {
    items: [], collection_revision_id: 'library2', limit: 50, offset: 0, type_counts: {}, has_more: false, total: 0,
  } });
  fireEvent.click(screen.getByRole('button', { name: '请助手拟资料提案' }));
  expect(await screen.findByText(/资料已变化/)).toBeTruthy();
  expect((screen.getByRole('checkbox', { name: /未定.*阿宁/ }) as HTMLInputElement).checked).toBe(false);
  expect(actions.openBookTask).not.toHaveBeenCalled();
});

it('只选择未定项时只讨论，不授权建档', async () => {
  answer();
  fireEvent.click(screen.getByRole('button', { name: '核对资料清单' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: /未定.*守夜人/ }));
  fireEvent.click(screen.getByRole('button', { name: '只讨论未定项' }));
  await waitFor(() => expect(actions.openBookTask).toHaveBeenCalledWith(expect.objectContaining({
    text: expect.stringContaining('守夜人'), readOnly: true,
  })));
});

it('资料读取失败不当成空库，重试后蓝图已变化也不允许沿用旧清单', async () => {
  vi.mocked(fetchMaterialLibrary).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
  answer();
  fireEvent.click(screen.getByRole('button', { name: '核对资料清单' }));
  fireEvent.click(await screen.findByRole('button', { name: '重试核对' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: /拟新增.*河神庙/ }));
  vi.mocked(readCreationGuide).mockResolvedValue(guide('v2'));
  fireEvent.click(screen.getByRole('button', { name: '请助手拟资料提案' }));
  expect(await screen.findByText(/全书蓝图已变更/)).toBeTruthy();
  expect(actions.openBookTask).not.toHaveBeenCalled();
});
