import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore } from '../../state/artifacts';
import type { AgentArtifactRow } from '../../services/agent';
import { usePlotNavigation } from '../plotNavigation';
import { PlotReviewCard } from './PlotReviewCard';
import { applyEvent, emptyProjection } from '../../domain/agentStream';

const chapter = { projectId: 'p', sessionId: 's', chapterId: 'c', chapterTitle: '第二章 暗号' };
const graph = { project_id: 'p', session_id: 's', chapter_id: 'c', id: 'g', title: '搜查船舱', revision: 3, status: 'review' };
const select = { ...chapter, ref: { graph_id: 'g', revision: 3, node_ids: ['a', 'b'] } };
const draft: AgentArtifactRow = {
  project_id: 'p', session_id: 's', target_chapter_id: 'c', artifact_id: 'a1', kind: 'chapter_continuation',
  turn_id: 't', attempt_id: 'at', title: '第二章', artifact_version: 1, target_document_id: 'doc',
  base_fingerprint: 'fp', content_ref: 'ref', content_sha256: 'sha', content_chars: 4, incomplete: false,
  applicable: true, applied_operation_id: null, created_at: 't1', updated_at: 't2',
  status: 'staged', source_manifest: { plot_confirmation_id: 'yes', plot_graph_id: 'g', plot_revision: 3 },
};

afterEach(() => {
  localStorage.clear();
  usePlotNavigation.getState().attach(null);
  useAgentStore.getState().reset();
  useArtifactsStore.getState().reset();
  vi.unstubAllGlobals();
});

it('草稿已就绪时可从输入框上方直达本版正文，保留单独的剧情图入口', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [{ ...graph, status: 'draft_ready' }] })));
  const open = vi.fn();
  useArtifactsStore.setState({ rows: [draft] });
  let reflow: (() => void) | undefined;
  const disconnect = vi.fn();
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) { reflow = callback; }
    observe() {}
    disconnect = disconnect;
  });
  render(<><ol><li data-turn="t"><div tabIndex={-1} id="plot-draft-a1">待审的正文</div></li></ol>
    <PlotReviewCard projectId="p" sessionId="s" onOpen={open} /></>);
  const card = screen.getByText('待审的正文');
  card.scrollIntoView = vi.fn();
  // Narrow layouts leave less vertical space than the preview requires.
  vi.spyOn(screen.getByRole('list'), 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 72, 350, 229));
  vi.spyOn(card, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 800, 350, 408));
  fireEvent.click(await screen.findByRole('button', { name: '查看草稿' }));
  expect(document.activeElement).toBe(card);
  expect(card.scrollIntoView).toHaveBeenCalledTimes(1);
  expect(card.scrollIntoView).toHaveBeenCalledWith({ block: 'start' });
  // The lazy answer above the draft expands after navigation.
  vi.spyOn(card, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 2200, 350, 450));
  reflow?.();
  expect(card.scrollIntoView).toHaveBeenCalledTimes(2);
  // Scrolling away is the author's decision.
  screen.getByRole('list').scrollTop = 120;
  reflow?.();
  expect(card.scrollIntoView).toHaveBeenCalledTimes(2);
  expect(disconnect).toHaveBeenCalled();
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByTestId('plot-review-card'));
  expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c', graphId: 'g' });
});

it('同图同版多次生成，只定位原回合的稿件，图打开时改为打开对应对话', async () => {
  const ready = { ...graph, status: 'draft_ready', turn_id: 't', artifact_id: 'a1' };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [ready] })));
  const open = vi.fn();
  useArtifactsStore.setState({ rows: [{ ...draft, artifact_id: 'old', turn_id: 'other' }, draft] });
  const view = <PlotReviewCard projectId="p" sessionId="s" onOpen={open} />;
  const { rerender } = render(<>
    <button id="plot-draft-old">旧候选</button>
    <button id="plot-draft-a1">当前候选</button>
    {view}
  </>);
  fireEvent.click(await screen.findByRole('button', { name: '查看草稿' }));
  expect(document.activeElement).toBe(screen.getByText('当前候选'));
  expect(open).not.toHaveBeenCalled();
  rerender(view);
  fireEvent.click(await screen.findByRole('button', { name: '查看草稿' }));
  expect(open).toHaveBeenCalledWith({ kind: 'conversation', sessionId: 's', turnId: 't', artifactId: 'a1' });
});

it('旧版提示缺少原件标识时不按数组顺序猜测，也不引用别章稿件', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [{ ...graph, status: 'draft_ready' }] })));
  useArtifactsStore.setState({ rows: [{ ...draft, artifact_id: 'old', turn_id: 'other' }, draft] });
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
  await screen.findByTestId('plot-review-card');
  expect(screen.queryByText('查看草稿')).toBeNull();
  act(() => useArtifactsStore.setState({ rows: [{ ...draft, target_chapter_id: 'third' }] }));
  expect(screen.queryByText('查看草稿')).toBeNull();
  expect(screen.getByText('草稿待应用')).toBeTruthy();
});

it('回合先结束、后台稍后登记候选时，提示能自行收尾且不再轮询', async () => {
  vi.useFakeTimers();
  try {
    const row = { ...graph, status: 'drafting' };
    const get = vi.fn(async () => Response.json({ items: [row] }));
    vi.stubGlobal('fetch', get);
    const open = vi.fn();
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
    await act(async () => {});
    expect(screen.getByText('正在起草')).toBeTruthy();
    row.status = 'draft_ready';
    await act(async () => vi.advanceTimersByTimeAsync(3000));
    expect(screen.getByText('草稿待应用')).toBeTruthy();
    expect(open).not.toHaveBeenCalled();
    const count = get.mock.calls.length;
    await act(async () => vi.advanceTimersByTimeAsync(12000));
    expect(get).toHaveBeenCalledTimes(count);
  } finally {
    vi.useRealTimers();
  }
});

it('关闭待确认提示只隐藏本机这一版，重新引用、切换任务或下一版仍可见', async () => {
  let row = graph;
  const fetch = vi.fn(async () => Response.json({ items: [row] }));
  vi.stubGlobal('fetch', fetch);
  const open = vi.fn();
  useAgentStore.getState().setDraft('s', '保留草稿');
  const card = <PlotReviewCard projectId="p" sessionId="s" onOpen={open} />;
  const first = render(card);
  fireEvent.click(await screen.findByRole('button', { name: '关闭剧情图提示' }));
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
  expect(open).not.toHaveBeenCalled();
  expect(useAgentStore.getState().drafts.s).toBe('保留草稿');
  expect(fetch).toHaveBeenCalledTimes(1);
  first.unmount();
  const next = render(card);
  await act(async () => {});
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
  act(() => usePlotNavigation.getState().attach(select));
  expect(screen.getByText('2 个节点')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '移除剧情引用' }));
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
  row = { ...graph, session_id: 'other' };
  next.rerender(<PlotReviewCard projectId="p" sessionId="other" onOpen={open} />);
  await screen.findByText('待你确认');
  row = { ...graph, revision: 4 };
  next.rerender(card);
  await screen.findByText('V4');
  expect(screen.getByText('待你确认')).toBeTruthy();
});

it('关闭一张提示保留其他图，同版来源过期也会重新提醒', async () => {
  let row = graph;
  const second = { ...graph, id: 'another', title: '另一章' };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [row, second] })));
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
  fireEvent.click((await screen.findAllByRole('button', { name: '关闭剧情图提示' }))[0]);
  expect(screen.getByTestId('plot-review-card').textContent).toContain('另一章');
  row = { ...graph, status: 'stale' };
  act(() => usePlotNavigation.getState().reload());
  await screen.findByText('需核对来源');
  expect(screen.getAllByTestId('plot-review-card')).toHaveLength(2);
});

it('原回合失败时保留单个卡片，后续回合不会伪装成仍在推演', async () => {
  const row = { ...graph, status: 'building', origin_turn_id: 'origin' };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [row] })));
  const failed = applyEvent(emptyProjection(), { type: 'run_failed', turn_id: 'origin', sequence: 1 });
  const projection = applyEvent(failed, { type: 'run_started', turn_id: 'next', sequence: 2 });
  useAgentStore.setState({ projectId: 'p', streams: { s: { sessionId: 's', projection, status: 'live', detail: null } } });
  const open = vi.fn();
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
  await screen.findByText('推演中断');
  fireEvent.click(screen.getByTestId('plot-review-card'));
  expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c', graphId: 'g' });
});

it('没有图时，使用对话上方同一张剧情卡显示章名，可打开、移除且保留草稿', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [] })));
  const open = vi.fn();
  useAgentStore.getState().setDraft('s', '保留作者输入');
  usePlotNavigation.getState().attach(chapter);
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
  const card = await screen.findByTestId('plot-review-card');
  expect(card.textContent).toContain('第二章 暗号');
  expect(card.textContent).toContain('待编排');
  fireEvent.click(card);
  expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c' });
  fireEvent.click(screen.getByRole('button', { name: '移除剧情引用' }));
  expect(open).toHaveBeenCalledTimes(1);
  expect(usePlotNavigation.getState().attachment).toBeNull();
  expect(useAgentStore.getState().drafts.s).toBe('保留作者输入');
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
});

it('重推引用与同一图的审阅状态合并，移除后恢复原卡', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [graph] })));
  const open = vi.fn();
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
  await screen.findByText('待你确认');
  act(() => usePlotNavigation.getState().attach(select));
  const card = screen.getByTestId('plot-review-card');
  expect(card.textContent).toContain('第二章 暗号');
  expect(card.textContent).toContain('V3');
  expect(card.textContent).toContain('2 个节点');
  fireEvent.click(card);
  expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c', graphId: 'g', nodeId: 'a' });
  fireEvent.click(screen.getByRole('button', { name: '移除剧情引用' }));
  expect(screen.getByTestId('plot-review-card').textContent).toContain('搜查船舱');
  expect(screen.getByText('待你确认')).toBeTruthy();
});

it('引用只在原项目、原会话显示，选定其他创作来源时隐藏', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [] })));
  usePlotNavigation.getState().attach(chapter);
  const { rerender } = render(<PlotReviewCard projectId="other" sessionId="s" />);
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
  rerender(<PlotReviewCard projectId="p" sessionId="other" />);
  expect(screen.queryByLabelText('章节剧情')).toBeNull();
  rerender(<PlotReviewCard projectId="p" sessionId="s" />);
  expect(screen.getByText('第二章 暗号')).toBeTruthy();
  act(() => useAgentStore.getState().setAuthorWorkflowSource({ kind: 'outline_draft', chapter_id: 'c' }, 'p', 's'));
  await waitFor(() => expect(screen.queryByLabelText('章节剧情')).toBeNull());
});

it('离开页面时重试可能已结束，同版报告编号变化仍刷新协作任务一次', async () => {
  const row = { ...graph, audit_id: 'old', audit_status: 'timed_out' };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [row] })));
  const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession').mockResolvedValue();
  try {
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
    await screen.findByText('审查超时');
    row.audit_id = 'new';
    row.audit_status = 'completed';
    act(() => { window.dispatchEvent(new Event('focus')); });
    await screen.findByText('待你确认');
    expect(refresh).toHaveBeenCalledExactlyOnceWith('p', 's');
  } finally { refresh.mockRestore(); }
});

it('已应用图补审完成后仍能回看，作者可以单独收起，不再显示待应用或待确认', async () => {
  const row = { ...graph, status: 'applied', audit_id: 'audit', audit_status: 'timed_out' };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [row] })));
  const open = vi.fn();
  const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession').mockResolvedValue();
  try {
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
    const card = await screen.findByTestId('plot-review-card');
    expect(card.textContent).toContain('审查超时');
    expect(card.textContent).toContain('已应用');
    expect(card.textContent).not.toMatch(/待应用|待你确认/);
    fireEvent.click(card);
    expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c', graphId: 'g' });
    row.audit_status = 'completed';
    act(() => { window.dispatchEvent(new Event('focus')); });
    await screen.findByText('已应用 · 补审完成');
    fireEvent.click(screen.getByRole('button', { name: '关闭剧情图提示' }));
    expect(screen.queryByTestId('plot-review-card')).toBeNull();
    row.audit_id = 'another';
    act(() => { window.dispatchEvent(new Event('focus')); });
    await screen.findByText('已应用 · 补审完成');
  } finally { refresh.mockRestore(); }
});

it('审查中断网后重新联网，恢复候稿对应超时状态和独立草稿入口', async () => {
  const row = { ...graph, status: 'draft_ready', audit_id: 'audit', audit_status: 'running' };
  const read = vi.fn(async () => Response.json({ items: [row] }));
  vi.stubGlobal('fetch', read);
  useArtifactsStore.setState({ rows: [draft] });
  const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession').mockResolvedValue();
  try {
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
    const card = await screen.findByTestId('plot-review-card');
    expect(card.textContent).toContain('审查中');
    expect(screen.getByRole('button', { name: '查看草稿' })).toBeTruthy();
    row.audit_status = 'timed_out';
    read.mockRejectedValueOnce(new TypeError('掉线'));
    act(() => { usePlotNavigation.getState().reload(); });
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    act(() => { window.dispatchEvent(new Event('online')); });
    await waitFor(() => expect(card.textContent).toContain('审查超时'));
    expect(refresh).toHaveBeenCalledExactlyOnceWith('p', 's');
    expect(read.mock.calls.length).toBe(3);
  } finally { refresh.mockRestore(); }
});

it('剧情图的审查超时不会被待确认覆盖，仍能打开正确的图', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({items:[{...graph,audit_status:'timed_out'}]})));
  const open = vi.fn();
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
  const card = await screen.findByTestId('plot-review-card');
  expect(card.textContent).toContain('审查超时');
  fireEvent.click(card);
  expect(open).toHaveBeenCalledWith({kind:'plot',chapterId:'c',graphId:'g'});
});
