import { act, fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PlotBatchPanel } from './PlotBatchPanel';
import { PlotReviewCard } from '../agent/PlotReviewCard';
import { usePlotNavigation } from '../plotNavigation';
import { sendJson } from '../../services/httpClient';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';

vi.mock('../../services/httpClient', () => ({ sendJson: vi.fn(), isTransportFailure: () => false }));
const result = (payload: object) => ({ response: { ok: true } as Response, payload });

it('recovers a review card without opening the dock and ignores another session', async () => {
  const open = vi.fn();
  const row = { id: 'g', chapter_id: 'b', session_id: 's', project_id: 'p', revision: 4, title: '密室', status: 'review' };
  vi.mocked(sendJson).mockResolvedValue(result({ items: [{ ...row, session_id: 'other', title: '别章' }, row] }));
  render(<PlotReviewCard projectId="p" sessionId="s" onOpen={open} />);
  const button = await screen.findByRole('button', { name: /密室/ });
  expect(open).not.toHaveBeenCalled();
  expect(screen.queryByText(/别章/)).toBeNull();
  fireEvent.click(button);
  expect(open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'b', graphId: 'g' });
});

it('only prefills planning for the current batch step', async () => {
  const prefill = vi.fn();
  const batch = { id: 'q', session_id: 's', project_id: 'p', mode: 'step', revision: 3, status: 'active',
    current_chapter_id: 'b', items: [{ chapter_id: 'b', title: '下一章', graph_id: null, status: 'waiting' }] };
  vi.mocked(sendJson).mockResolvedValue(result({ items: [batch] }));
  render(<PlotBatchPanel projectId="p" sessionId="s" chapters={[]} onPrefill={prefill} />);
  fireEvent.click(await screen.findByRole('button', { name: /编排本章/ }));
  expect(prefill).toHaveBeenCalledWith(expect.stringContaining('下一章'));
  expect(usePlotNavigation.getState().attachment).toMatchObject({ projectId: 'p', sessionId: 's', chapterId: 'b', chapterTitle: '下一章' });
});

const rows = [
  { chapter_id: 'a', title: '雨后', graph_id: 'g1', status: 'applied' },
  { chapter_id: 'b', title: '渡船', graph_id: 'g2', status: 'applied' },
];
const done = { id: 'finished', project_id: 'p', session_id: 's', mode: 'step', status: 'completed',
  revision: 3, current_chapter_id: null, items: rows };

it('opens a completed chapter from history without starting a task, and still allows a new queue', async () => {
  const prefill = vi.fn(), select = vi.fn();
  vi.mocked(sendJson).mockResolvedValue(result({ items: [
    { ...done, id: 'other', session_id: 'other', items: [{ ...rows[0], title: '其他任务' }] }, done,
  ] }));
  render(<PlotBatchPanel projectId="p" sessionId="s" chapters={[]} onPrefill={prefill} onSelectChapter={select} />);
  expect(await screen.findByText(/已完成.*2 章/)).toBeTruthy();
  expect(screen.queryByText('其他任务')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /查看.*渡船/ }));
  expect(usePlotNavigation.getState().target).toMatchObject({ projectId: 'p', sessionId: 's', chapterId: 'b', graphId: 'g2' });
  expect(select).toHaveBeenCalledOnce();
  expect(prefill).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: '创建连写队列' })).toBeTruthy();
});

it('keeps staged drafts reviewable and refreshes the mounted queue on prose application', async () => {
  const prefill = vi.fn();
  const waiting = { ...done, mode: 'continuous', status: 'active', current_chapter_id: 'a',
    items: rows.map(row => ({ ...row, status: 'draft_ready' })) };
  vi.mocked(sendJson).mockResolvedValueOnce(result({ items: [waiting] })).mockResolvedValue(result({ items: [done] }));
  render(<PlotBatchPanel projectId="p" sessionId="s" chapters={[]} onPrefill={prefill} />);
  expect(await screen.findByText(/待确认正文/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: '创建连写队列' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '查看当前图' }));
  expect(prefill).not.toHaveBeenCalled();
  act(() => notifyChapterWorkflow('p', 'prose', 'a'));
  expect(await screen.findByText(/已完成.*2 章/)).toBeTruthy();
});
