import { act, renderHook } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { useAgentStore } from '../../state/agent';
import { usePlotNavigation } from '../plotNavigation';
import { useComposerTarget, useOpenChapterTask } from './chapterTask';
import { useComposerDraft } from './composer/useComposerDraft';

function row(id: string, chapter_id: string | null) {
  return {
    id, chapter_id, project_id: 'alpha', title: '对话', agent_id: 'story', context: {},
    authorization_mode: 'ask' as const, archived: false, created_at: '', updated_at: '',
  };
}

beforeEach(() => {
  useAgentStore.getState().reset();
  useAgentStore.setState({ projectId: 'alpha', status: 'ready' });
});

function setup(activeTabId: string) {
  const selectSessionTab = vi.fn();
  const nav = {
    projectId: 'alpha', navigationEpoch: { current: 0 }, requireProject: () => true,
    withMaterialGuard: (_: string, ready: () => void) => ready(), selectSessionTab, enterWorkspace: vi.fn(), openInDock: vi.fn(),
  };
  const view = renderHook((id: string) => {
    const actions = useOpenChapterTask({ ...nav, activeTabId: id });
    const options = useComposerTarget('alpha', id);
    const composer = useComposerDraft('alpha', id, options.setTargetSelection, options.setWritePolicy);
    return { ...actions, ...options, ...composer };
  }, { initialProps: activeTabId });
  return { ...view, selectSessionTab, dock: nav.openInDock };
}

it('全书请求使用无章节的对话，原来输入的文字要经作者选择后才会替换', () => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '之前的要求' } });
  const { result } = setup('book');
  act(() => result.current.openBookTask({ title: '复盘全书', text: '请检查全书', readOnly: true }));
  expect(result.current.safePrefill).toBe(true);
  expect(result.current.draft).toBe('之前的要求');
  expect(result.current.writePolicy).toBeUndefined();
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.draft).toBe('请检查全书');
  expect(result.current.writePolicy).toBe('no_write');
  expect(result.current.targetSelection).toBeNull();
});

const selectedTask = {
  title: '拟定全书设定', text: '请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。',
  candidateOnly: true, bookSelection: { sections: ['themes'], character_ids: [], base_revision_id: 'v1' },
};

it.each(['no_write', 'no_candidate'] as const)('定向设定请求不能拼接旧输入或扩大 %s 的限制', policy => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '之前的要求' },
    composerTargets: { book: { projectId: 'alpha', writePolicy: policy } } });
  const { result } = setup('book');
  act(() => result.current.openBookTask(selectedTask));
  expect(result.current.replacingMaterial).toBe(true);
  act(() => result.current.dismissSafePrefill());
  expect(result.current.draft).toBe('之前的要求');
  expect(result.current.writePolicy).toBe(policy);
  expect(result.current.bookSelection).toBeUndefined();
  act(() => result.current.openBookTask(selectedTask));
  act(() => result.current.acceptSafePrefill(true));
  expect(result.current.draft).toBe(selectedTask.text);
  expect(result.current.writePolicy).toBe('no_write');
  expect(result.current.bookSelection).toEqual(selectedTask.bookSelection);
});

it('讨论设定只可替换已有内容，普通任务仍可追加', () => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '之前的要求' } });
  const { result } = setup('book');
  act(() => result.current.openBookTask({ title: '讨论全书设定', text: '只讨论', readOnly: true, replaceOnly: true }));
  expect(result.current.replacingMaterial).toBe(true);
  act(() => result.current.acceptSafePrefill(true));
  expect(result.current.draft).toBe('只讨论');
  act(() => result.current.openBookTask({ title: '复盘', text: '展开说说' }));
  expect(result.current.replacingMaterial).toBe(false);
  act(() => result.current.acceptSafePrefill(true));
  expect(result.current.draft).toBe('只讨论\n\n展开说说');
});

it('选择范围跟着原对话，改目标或清空草稿会取消，普通预填也不能覆盖或拼接原稿', () => {
  useAgentStore.setState({ sessions: [row('book', null), row('other', null)] });
  const { result, rerender } = setup('book');
  act(() => result.current.openBookTask(selectedTask));
  rerender('other');
  expect(result.current.bookSelection).toBeUndefined();
  rerender('book');
  expect(result.current.bookSelection).toEqual(selectedTask.bookSelection);
  act(() => useAgentStore.getState().prefillComposer('另一个问题'));
  expect(result.current.draft).toBe(selectedTask.text);
  expect(result.current.replacingMaterial).toBe(true);
  act(() => result.current.acceptSafePrefill(true));
  expect(result.current.draft).toBe('另一个问题');
  expect(result.current.bookSelection).toBeUndefined();
  act(() => result.current.changeDraft(''));
  act(() => result.current.openBookTask(selectedTask));
  act(() => result.current.setTargetSelection({ kind: 'chapter', id: 'one', label: '第一章' }));
  expect(result.current.bookSelection).toBeUndefined();
  expect(result.current.writePolicy).toBe('no_write');
  act(() => result.current.setTargetSelection(null));
  act(() => result.current.openBookTask(selectedTask));
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.bookSelection).toEqual(selectedTask.bookSelection);
  act(() => result.current.changeDraft(''));
  expect(result.current.bookSelection).toBeUndefined();
});

it('设定正在预览或等候受理，不把另一条预填当成它的输入', () => {
  useAgentStore.setState({ sessions: [row('book', null)] });
  const { result } = setup('book');
  act(() => result.current.openBookTask(selectedTask));
  act(() => {
    const agent = useAgentStore.getState();
    agent.beginOptimisticMessage('book', selectedTask.text);
    agent.setDraft('book', '');
    agent.prefillComposer('另一条输入', { targetSessionId: 'book' });
  });
  expect(result.current.draft).toBe('');
  expect(result.current.taskBlocked).toBe(true);
  expect(result.current.bookSelection).toEqual(selectedTask.bookSelection);
});

it('从章节发起定向设定时冻结选择，另开全书任务，不挪用章节输入', async () => {
  const selection = { ...selectedTask.bookSelection, sections: ['themes'] };
  const active = row('chapter', 'one');
  useAgentStore.setState({ sessions: [active], drafts: { chapter: '写本章' } });
  const create = vi.spyOn(useAgentStore.getState(), 'createSession').mockImplementation(async () => {
    useAgentStore.setState({ sessions: [active, row('book', null)] });
    return 'book';
  });
  try {
    const { result, rerender, selectSessionTab } = setup('chapter');
    await act(async () => {
      result.current.openBookTask({ ...selectedTask, bookSelection: selection });
      selection.sections.push('notes');
    });
    expect(selectSessionTab).toHaveBeenCalledWith('book');
    expect(result.current.draft).toBe('写本章');
    expect(result.current.bookSelection).toBeUndefined();
    rerender('book');
    expect(result.current.draft).toBe(selectedTask.text);
    expect(result.current.bookSelection).toEqual(selectedTask.bookSelection);
  } finally { create.mockRestore(); }
});

it('创作引导核查已保存正文时保留输入，确认预填后只读绑定当前会话的具体章节', () => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '之前的要求' } });
  const { result, selectSessionTab } = setup('book');
  act(() => result.current.requestGuideReview('one', '第一章 旧信'));
  expect(result.current.safePrefill).toBe(true);
  expect(result.current.draft).toBe('之前的要求');
  expect(result.current.writePolicy).toBeUndefined();
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.targetSelection).toMatchObject({ kind: 'chapter', id: 'one', label: '第一章 旧信' });
  expect(result.current.draft).toContain('一致性');
  expect(result.current.writePolicy).toBe('no_write');
  expect(useAgentStore.getState().workflow).toBe('continuity_check');
  expect(useAgentStore.getState().pending).toEqual({});
  expect(selectSessionTab).not.toHaveBeenCalled();
});

it('引导的剧情编排预填待确认时切换对话，不复用上一章的请求', () => {
  useAgentStore.setState({ sessions: [row('book', null), row('other', 'two')], drafts: { book: '之前的要求', other: '第二章' } });
  const { result, rerender } = setup('book');
  act(() => result.current.requestGuideDraft('one'));
  expect(result.current.safePrefill).toBe(true);
  rerender('other');
  expect(result.current.safePrefill).toBe(false);
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.draft).toBe('第二章');
  expect(result.current.targetSelection).toBeNull();
  expect(useAgentStore.getState().workflow).toBe('');
});
it('作者另选蓝图后不再套用待确认的旧章审校请求', () => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '之前的要求' } });
  const { result } = setup('book');
  act(() => result.current.requestGuideReview('one'));
  act(() => useAgentStore.getState().setAuthorWorkflowSource({ kind: 'blueprint_draft', chapter_id: 'two' }, 'alpha', 'book'));
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.taskBlocked).toBe(true);
  expect(result.current.draft).toBe('之前的要求');
  expect(result.current.writePolicy).toBeUndefined();
  expect(result.current.targetSelection).toBeNull();
});

it('整理资料只能请求待审候选，不能把提案要求追加进上一段素材', () => {
  useAgentStore.setState({ sessions: [row('book', null)], drafts: { book: '讨论\n以下是我选的素材，保留原意。\n「素材」' } });
  const { result } = setup('book');
  act(() => result.current.openBookTask({ title: '核对资料', text: '整理为提案', candidateOnly: true }));
  expect(result.current.replacingMaterial).toBe(true);
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.draft).toBe('整理为提案');
  expect(result.current.writePolicy).toBe('candidate_only');
});

it('切到目标任务前不消费预填，若待确认时换了来源，保留原来的草稿与引用', () => {
  useAgentStore.setState({ sessions: [row('s1', 'one'), row('s2', 'two')], drafts: { s1: '甲', s2: '乙' } });
  const { result, rerender, selectSessionTab } = setup('s1');
  act(() => result.current.openChapterTask({ chapterId: 'two', title: '第二章', text: '请讨论' }));
  expect(selectSessionTab).toHaveBeenCalledWith('s2');
  expect(result.current.draft).toBe('甲');
  rerender('s2');
  expect(result.current.safePrefill).toBe(true);
  act(() => useAgentStore.getState().setAuthorWorkflowSource({ kind: 'outline_draft', chapter_id: 'one' }, 'alpha', 's2'));
  act(() => result.current.acceptSafePrefill(false));
  expect(result.current.taskBlocked).toBe(true);
  expect(result.current.draft).toBe('乙');
});

it('从第二章继续第三章时同时选对话和图，避开目标不符的旧对话，保留两章的输入', () => {
  useAgentStore.setState({ sessions: [row('s2', 'two'), row('wrong', 'three'), row('s3', 'three')],
    composerTargets: { wrong: { projectId: 'alpha', target: { kind: 'chapter', id: 'two', label: '第二章' } } },
    drafts: { s2: '第二章意见', wrong: '上章的资料', s3: '第三章指令' }, pending: { s2: {} as never } });
  const { result, selectSessionTab, dock } = setup('s2');
  act(() => result.current.continueChapter({ chapterId: 'three', title: '第三章' }));
  expect(selectSessionTab).toHaveBeenCalledWith('s3');
  expect(usePlotNavigation.getState().target).toMatchObject({ projectId: 'alpha', sessionId: 's3', chapterId: 'three' });
  expect(dock).toHaveBeenCalledWith('plot');
  expect(useAgentStore.getState().drafts).toMatchObject({ s2: '第二章意见', s3: '第三章指令' });
  expect(useAgentStore.getState().composerRequest).toBeNull();
});

it('继续新章只创建一次任务，定位目标但不自动发送或填入指令', async () => {
  const create = vi.fn(async () => { useAgentStore.setState({sessions:[row('s3', 'three')]}); return 's3'; });
  const previous = useAgentStore.getState().createSession;
  useAgentStore.setState({createSession: create});
  try {
    const { result, selectSessionTab, dock } = setup('s2');
    await act(async () => {
      result.current.continueChapter({chapterId:'three',title:'第三章'});
      result.current.continueChapter({chapterId:'three',title:'第三章'});
    });
    expect(create).toHaveBeenCalledOnce();
    expect(selectSessionTab).toHaveBeenCalledExactlyOnceWith('s3');
    expect(dock).toHaveBeenCalledOnce();
    expect(useAgentStore.getState().composerTargets.s3?.target).toEqual({kind:'chapter',id:'three',label:'第三章'});
    expect(useAgentStore.getState().composerRequest).toBeNull();
  } finally { useAgentStore.setState({createSession:previous}); }
});

it('回到仍在排队的第三章时只查看已有任务，不重复创建任务或修改待发送输入', () => {
  const held = {projectId:'alpha',requestId:'held',context:{chapter_id:'three'},content:'等待'};
  useAgentStore.setState({ sessions:[row('s2','two'),row('s3','three')], pending:{s3:held} });
  const create = vi.spyOn(useAgentStore.getState(), 'createSession').mockResolvedValue(null);
  try {
    const { result, selectSessionTab } = setup('s2');
    act(() => result.current.continueChapter({chapterId:'three',title:'第三章'}));
    expect(create).not.toHaveBeenCalled();
    expect(selectSessionTab).toHaveBeenCalledWith('s3');
    expect(useAgentStore.getState().pending.s3).toBe(held);
  } finally { create.mockRestore(); }
});
