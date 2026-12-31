import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useArtifactsStore } from '../state/artifacts';
import { useAgentStore } from '../state/agent';
import { useDraftReviewStore } from '../state/draftReview';
import { useStoryStore } from '../state/story';
import type { AgentArtifactRow, AgentSessionRow } from '../services/agent';
import { useAppLinkNavigation } from './useAppLinkNavigation';

afterEach(() => {
  useArtifactsStore.setState(useArtifactsStore.getInitialState());
  useAgentStore.setState({ sessions: [] });
  useStoryStore.setState(useStoryStore.getInitialState());
  useDraftReviewStore.getState().closeDraft();
});

function navigationArgs(selectTask: (id: string, onSelected?: () => void) => void = vi.fn()): Parameters<typeof useAppLinkNavigation>[0] {
  return {
    navigationEpoch: { current: 0 },
    workspaceSection: 'task', openInDock: vi.fn(), setCenterSurface: vi.fn(), setWorkspaceSection: vi.fn(),
    setVersionTab: vi.fn(), setVersionProposalsView: vi.fn(), setVersionTargetProposalId: vi.fn(), setVersionNavToken: vi.fn(),
    projectId: 'p', sessionId: 'current', tasks: [{ id: 'original' }], selectTask,
    requireProject: () => true, withMaterialGuard: (_: string, f: () => void) => f() };
}

it('打开资料前经过编辑保护，切换到新目标后忽略过期的懒加载请求', async () => {
  const args = navigationArgs();
  const { result } = renderHook(() => useAppLinkNavigation(args));
  act(() => result.current.handleOpenAppLink({ kind: 'story-entity', entityId: 'c1' }));
  await waitFor(() => expect(args.openInDock).toHaveBeenCalledWith('story'));
  expect(useStoryStore.getState().entityOpenRequest?.entityId).toBe('c1');
  act(() => {
    result.current.handleOpenAppLink({ kind: 'story-entity', entityId: 'c2' });
    args.navigationEpoch!.current += 1;
  });
  await act(async () => { await vi.dynamicImportSettled(); });
  expect(args.openInDock).toHaveBeenCalledTimes(1);
  expect(useStoryStore.getState().entityOpenRequest?.entityId).toBe('c1');
});

it('资料编辑保护放行前已换项目时，不向新项目发送旧资料的定位请求', async () => {
  const args = navigationArgs();
  let allow = () => {};
  args.withMaterialGuard = (_reason, action) => { allow = action; };
  const { result, rerender } = renderHook(({ projectId }) => useAppLinkNavigation({ ...args, projectId }),
    { initialProps: { projectId: 'p' } });
  act(() => result.current.handleOpenAppLink({ kind: 'story-entity', entityId: 'c1' }));
  rerender({ projectId: 'other' });
  await act(async () => { allow(); await vi.dynamicImportSettled(); });
  expect(args.openInDock).not.toHaveBeenCalled();
  expect(useStoryStore.getState().entityOpenRequest).toBeNull();
});

const draftLink = { kind: 'conversation', sessionId: 'original', turnId: 'turn', artifactId: 'artifact', openDraft: true } as const;
const draft = {
  project_id: 'p', session_id: 'original', turn_id: 'turn', artifact_id: 'artifact',
  status: 'staged', incomplete: false, kind: 'draft', artifact_version: 1,
} as AgentArtifactRow;

it('作者选择待审草稿后等会话和对应投影到齐才打开对照，必要时读下一页', async () => {
  const args = navigationArgs((_id, selected) => selected?.());
  const { result, rerender } = renderHook(({ sessionId }) =>
    useAppLinkNavigation({ ...args, sessionId }), { initialProps: { sessionId: 'current' } });
  const loadMore = vi.fn(async () => {
    useArtifactsStore.setState({ rows: [draft], hasMore: false });
  });
  act(() => result.current.handleOpenAppLink(draftLink));
  expect(useDraftReviewStore.getState().selected).toBeNull();
  rerender({ sessionId: 'original' });
  expect(useDraftReviewStore.getState().selected).toBeNull();
  act(() => useArtifactsStore.setState({
    projectId: 'p', sessionId: 'original', status: 'ready', hasMore: true, nextCursor: 'older', loadMore,
  }));
  await waitFor(() => expect(useDraftReviewStore.getState().selected).toEqual({
    projectId: 'p', sessionId: 'original', turnId: 'turn', artifactId: 'artifact',
  }));
  expect(loadMore).toHaveBeenCalledTimes(1);
});

it('起始页提供的非 ASCII 成果标识可以按原值匹配，并不扩展链接 URL 的语法', () => {
  const args = navigationArgs((_id, selected) => selected?.());
  useArtifactsStore.setState({ projectId: 'p', sessionId: 'original', status: 'ready',
    rows: [{ ...draft, artifact_id: '辛' }] });
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  act(() => result.current.handleOpenAppLink({ ...draftLink, artifactId: '辛' }));
  expect(useDraftReviewStore.getState().selected?.artifactId).toBe('辛');
});

it.each([
  { turn_id: 'other' }, { session_id: 'other' }, { project_id: 'other' }, { artifact_id: 'other' },
  { status: 'applied' }, { incomplete: true }, { kind: 'outline' },
])('草稿身份、类型或状态不符时不打开审阅 %o', async (patch) => {
  const args = navigationArgs((_id, selected) => selected?.());
  useArtifactsStore.setState({
    projectId: 'p', sessionId: 'original', status: 'ready', rows: [{ ...draft, ...patch } as AgentArtifactRow],
  });
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  act(() => result.current.handleOpenAppLink(draftLink));
  await waitFor(() => expect(result.current.appLinkNotice).toMatch(/草稿/));
  expect(useDraftReviewStore.getState().selected).toBeNull();
});

it('编辑保护未通过时，即使同会话已有成果也不打开草稿', () => {
  const args = navigationArgs();
  useArtifactsStore.setState({ projectId: 'p', sessionId: 'original', status: 'ready', rows: [draft] });
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  act(() => result.current.handleOpenAppLink(draftLink));
  expect(useDraftReviewStore.getState().selected).toBeNull();
});

it('作者改选其他页面后，迟到的草稿投影不抢占右栏', () => {
  const args = navigationArgs((_id, selected) => selected?.());
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  act(() => result.current.handleOpenAppLink(draftLink));
  args.navigationEpoch!.current += 1;
  act(() => useArtifactsStore.setState({ projectId: 'p', sessionId: 'original', status: 'ready', rows: [draft] }));
  expect(useDraftReviewStore.getState().selected).toBeNull();
});

it('翻页期间作者已手动选择其他草稿，不覆盖新选择', () => {
  const args = navigationArgs((_id, selected) => selected?.());
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  useArtifactsStore.setState({ projectId: 'p', sessionId: 'original', status: 'ready', loadingMore: true });
  act(() => result.current.handleOpenAppLink(draftLink));
  const another = { projectId: 'p', sessionId: 'original', turnId: 't2', artifactId: 'another' };
  act(() => useDraftReviewStore.getState().openDraft(another));
  act(() => useArtifactsStore.setState({ loadingMore: false, rows: [draft] }));
  expect(useDraftReviewStore.getState().selected).toEqual(another);
});

it('切换项目后同名会话、回合、草稿不承接上一个项目的审阅意图', () => {
  const args = navigationArgs((_id, selected) => selected?.());
  const { result, rerender } = renderHook(({ projectId }) => useAppLinkNavigation({ ...args, projectId, sessionId: 'original' }),
    { initialProps: { projectId: 'p' } });
  act(() => result.current.handleOpenAppLink(draftLink));
  rerender({ projectId: 'other' });
  act(() => useArtifactsStore.setState({ projectId: 'other', sessionId: 'original', status: 'ready',
    rows: [{ ...draft, project_id: 'other' }] }));
  expect(useDraftReviewStore.getState().selected).toBeNull();
});

it('投影还未刷新的本地已写入修稿不再作为待审打开', () => {
  const args = navigationArgs((_id, selected) => selected?.());
  useArtifactsStore.setState({ projectId: 'p', sessionId: 'original', status: 'ready', rows: [draft],
    reviews: { artifact: { version: 1, appliedCandidate: 'candidate' } } });
  const { result } = renderHook(() => useAppLinkNavigation({ ...args, sessionId: 'original' }));
  act(() => result.current.handleOpenAppLink(draftLink));
  expect(result.current.appLinkNotice).toContain('待审草稿');
  expect(useDraftReviewStore.getState().selected).toBeNull();
});

it('跨项目的缓存会话不接受定位请求', () => {
  const args = navigationArgs();
  useAgentStore.setState({ sessions: [{ id: 'another', project_id: 'other' } as AgentSessionRow] });
  const { result } = renderHook(() => useAppLinkNavigation(args));
  act(() => result.current.handleOpenAppLink({ ...draftLink, sessionId: 'another' }));
  expect(args.selectTask).not.toHaveBeenCalled();
  expect(result.current.appLinkNotice).toContain('未找到对应对话');
});

it('从本章返回原会话时，等待原回合的指定成果卡挂载再定位', async () => {
  const selectTask = vi.fn();
  const args = navigationArgs(selectTask);
  const { result, rerender, unmount } = renderHook(({ sessionId }) =>
    useAppLinkNavigation({ ...args, sessionId }),
  { initialProps: { sessionId: 'current' } });
  const turn = document.createElement('div');
  const card = document.createElement('button');
  turn.dataset.turn = 'other';
  card.dataset.artifact = 'artifact';
  turn.append(card);
  document.body.append(turn);
  try {
    act(() => result.current.handleOpenAppLink({ kind: 'conversation', sessionId: 'original', turnId: 'turn', artifactId: 'artifact' }));
    expect(selectTask).toHaveBeenCalledWith('original');
    rerender({ sessionId: 'original' });
    expect(document.activeElement).not.toBe(card);
    const exact = turn.cloneNode(true) as HTMLElement;
    exact.dataset.turn = 'turn';
    turn.append(exact);
    await waitFor(() => expect(document.activeElement).toBe(exact.firstChild));
    expect(useDraftReviewStore.getState().selected).toBeNull();
  } finally {
    turn.remove();
    unmount();
  }
});
