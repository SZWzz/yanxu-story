import { describe, expect, it } from 'vitest';

import { sessionTaskTitle } from './taskTitle';

describe('sessionTaskTitle', () => {
  it('keeps the title the author or the server already has', () => {
    expect(sessionTaskTitle({ title: '按蓝图重写第一章', updated_at: '2026-12-12T08:00:00Z' })).toBe(
      '按蓝图重写第一章',
    );
  });

  it('gives an untitled session a date so two of them are distinguishable', () => {
    expect(sessionTaskTitle({ title: '', updated_at: '2026-12-12T12:00:00Z' })).toBe(
      '未命名任务 · 12/12',
    );
    expect(sessionTaskTitle({ title: '   ', updated_at: '2026-12-12T12:00:00Z' })).toBe(
      '未命名任务 · 12/12',
    );
  });

  it('does not invent a date when the server did not give one', () => {
    expect(sessionTaskTitle({ title: '', updated_at: '' })).toBe('未命名任务');
    expect(sessionTaskTitle({ title: '', updated_at: 'not-a-date' })).toBe('未命名任务');
  });
});
