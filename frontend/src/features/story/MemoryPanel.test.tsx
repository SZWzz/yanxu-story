import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { activateLongTerm, fetchMemoryFace, proposeLongTerm } from '../../services/memory';
import type { MemoryRow } from '../../services/memory';
import { useMemoryStore } from '../../state/memory';
import { MemoryPanel } from './MemoryPanel';

vi.mock('../../services/memory', () => ({
  fetchMemoryFace: vi.fn(),
  proposeLongTerm: vi.fn(),
  activateLongTerm: vi.fn(),
  forgetLongTerm: vi.fn(),
  replaceShortTerm: vi.fn(),
}));

function row(over: Partial<MemoryRow> = {}): MemoryRow {
  return {
    id: 'm1',
    kind: 'preference',
    title: '',
    summary: '',
    content: '喜欢短句',
    status: 'candidate',
    confidence: 0.5,
    revision: 1,
    updated_at: '',
    ...over,
  };
}

const face = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  face: { projectId: 'alpha', profile: null, shortTerm: null, active: [], candidates: [], ...over },
});

beforeEach(() => {
  useMemoryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchMemoryFace).mockResolvedValue(face() as never);
});

describe('memory panel', () => {
  it('keeps the two piles visibly different: only a candidate can be adopted', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(
      face({
        active: [row({ id: 'a1', status: 'active' })],
        candidates: [row({ id: 'c1', content: '偏好：少用形容词' })],
      }) as never,
    );
    render(<MemoryPanel projectId="alpha" />);

    await waitFor(() => expect(screen.getByTestId('memory-active-row')).toBeTruthy());
    expect(screen.getByText('偏好：少用形容词')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: '采用' })).toHaveLength(1);
    // 已采用的那一堆不能出现"采用"按钮：那会让边界看起来是可重复点的。
    const adopted = screen.getByTestId('memory-active-row');
    expect(adopted.textContent).toContain('喜欢短句');
  });

  it('proposes into the candidate pile, never straight into the active one', async () => {
    vi.mocked(proposeLongTerm).mockResolvedValueOnce({ kind: 'ok', row: row({ id: 'c9' }) });
    render(<MemoryPanel projectId="alpha" />);
    await waitFor(() => expect(fetchMemoryFace).toHaveBeenCalled());

    fireEvent.click(screen.getByRole('button', { name: /记忆类型/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'constraint' }));
    fireEvent.change(screen.getByLabelText('新记忆内容'), { target: { value: '船名不能改' } });
    fireEvent.click(screen.getByRole('button', { name: '记为候选' }));

    await waitFor(() => expect(screen.getByTestId('memory-candidate-row')).toBeTruthy());
    expect(screen.queryAllByTestId('memory-active-row')).toHaveLength(0);
    // 面板只交自己收到的那两样：候选状态由服务层/服务端决定，界面不预先盖章。
    expect(proposeLongTerm).toHaveBeenCalledWith('alpha', { kind: 'constraint', content: '船名不能改' });
  });

  it('activates with the revision the row it rendered carries', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(
      face({ candidates: [row({ id: 'c1', revision: 7 })] }) as never,
    );
    vi.mocked(activateLongTerm).mockResolvedValueOnce({
      kind: 'ok',
      row: row({ id: 'c1', status: 'active', revision: 8 }),
    });
    render(<MemoryPanel projectId="alpha" />);
    await waitFor(() => expect(screen.getByTestId('memory-candidate-row')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '采用' }));
    await waitFor(() => expect(activateLongTerm).toHaveBeenCalledWith('alpha', 'c1', 7));
    await waitFor(() => expect(screen.getByTestId('memory-active-row')).toBeTruthy());
  });

  it('says it could not read the face instead of showing two empty piles', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce({ kind: 'failed', detail: 'network' } as never);
    render(<MemoryPanel projectId="alpha" />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('读不到记忆面：network');
  });
});
