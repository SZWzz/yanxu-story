import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { TaskBatchItems } from './TaskBatchItems';

const rows = [
  {
    batchItem: {
      batch_item_id: 'batch-item-1', item_id: 'item-1', ordinal: 0, status: 'succeeded',
      turn_id: 'turn-1', attempt_id: 'attempt-1', run_id: 'run-1', created_at: '', updated_at: '',
    },
    label: '第一章',
    canSelect: false,
  },
  {
    batchItem: {
      batch_item_id: 'batch-item-2', item_id: 'item-2', ordinal: 1, status: 'pending',
      turn_id: null, attempt_id: null, run_id: null, created_at: '', updated_at: '',
    },
    label: '第二章',
    canSelect: true,
  },
];

describe('TaskBatchItems', () => {
  it('shows real task status and only offers the currently eligible target', () => {
    const onSelect = vi.fn();
    render(<TaskBatchItems rows={rows} onSelect={onSelect} />);

    expect(screen.getByRole('list', { name: '批次目标进度' })).toBeTruthy();
    expect(screen.getByText(/第一章/)).toBeTruthy();
    expect(screen.getByText('已完成')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /选择此项到输入区.*第一章/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /选择此项到输入区.*第二章/ }));
    expect(onSelect).toHaveBeenCalledWith('item-2');
  });

  it('keeps retry attempts visible in the row details', () => {
    render(<TaskBatchItems rows={[
      {
        ...rows[0],
        batchItem: {
          ...rows[0].batchItem,
          status: 'failed',
          attempts: [
            { id: 'attempt-1', attempt_no: 1, status: 'failed' },
            { id: 'attempt-2', attempt_no: 2, status: 'outcome_unknown' },
          ] as never,
        },
      },
    ]} onSelect={() => {}} />);

    expect(screen.getByText('失败')).toBeTruthy();
    expect(screen.getByText('第 1 次 失败；第 2 次 结果未知')).toBeTruthy();
  });
});
