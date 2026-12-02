import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fetchChapters, fetchStoryGraph, type StoryChapterRow, type StoryGraphResult } from '../../../services/story';
import { MaterialQuickAccess } from './MaterialQuickAccess';

vi.mock('../../../services/story', () => ({ fetchChapters: vi.fn(), fetchStoryGraph: vi.fn() }));
const chapter = (projectId = 'alpha'): StoryChapterRow => ({
  id: 'ch_1', project_id: projectId, note_path: '第一章.md', title: '第一章', status: 'draft', pov_entity_id: null,
  participant_entity_ids: [], contract: {}, current_revision_id: 'r', content_hash: '', created_at: '', updated_at: '',
});
const graph = (projectId = 'alpha'): StoryGraphResult => ({ kind: 'ok', graph: {
  project_id: projectId, nodes: [{ id: 'ent_1', type: 'entity', label: '旧港', status: 'active', level: 1 }], edges: [],
  scope: { viewer_entity_id: null, at_position_id: null, reader_position_id: null, filtered: false, limited: false },
  page: { depth: 2, node_limit: 50, edge_limit: 100, truncated: false, can_continue: false, continuation: null }, withheld: [],
} });
const props = { projectId: 'alpha', activePath: '第一章.md', recent: [], onOpen: vi.fn(), onClear: vi.fn() };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapter()] });
  vi.mocked(fetchStoryGraph).mockResolvedValue(graph());
});

it('换项目时不显示旧关联，迟到的旧项目响应不会覆盖新页面', async () => {
  let finish!: (result: StoryGraphResult) => void;
  vi.mocked(fetchStoryGraph).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const { rerender } = render(<MaterialQuickAccess {...props} />);
  fireEvent.click(screen.getByRole('button', { name: '本章资料' }));
  await vi.waitFor(() => expect(fetchStoryGraph).toHaveBeenCalled());
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapter('beta')] });
  vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'failed', detail: 'offline' });
  rerender(<MaterialQuickAccess {...props} projectId="beta" />);
  expect(screen.queryByRole('button', { name: '本章资料 旧港' })).toBeNull();
  await screen.findByText('本章关联资料读取失败，请重试。');
  await act(async () => { finish(graph()); });
  expect(screen.queryByRole('button', { name: '本章资料 旧港' })).toBeNull();
});

it('读取失败可重试，不把失败说成没有关联', async () => {
  vi.mocked(fetchStoryGraph).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
  render(<MaterialQuickAccess {...props} />);
  fireEvent.click(screen.getByRole('button', { name: '本章资料' }));
  await screen.findByText('本章关联资料读取失败，请重试。');
  expect(screen.queryByText(/尚未登记本章关联/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '刷新本章资料' }));
  fireEvent.click(await screen.findByRole('button', { name: '本章资料 旧港' }));
  expect(props.onOpen).toHaveBeenCalledWith('ent_1');
});

it('响应属于其它项目时明确拒绝展示名称', async () => {
  vi.mocked(fetchStoryGraph).mockResolvedValueOnce(graph('beta'));
  render(<MaterialQuickAccess {...props} />);
  fireEvent.click(screen.getByRole('button', { name: '本章资料' }));
  await screen.findByText('本章关联资料读取失败，请重试。');
  expect(screen.queryByRole('button', { name: '本章资料 旧港' })).toBeNull();
});
