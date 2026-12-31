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
