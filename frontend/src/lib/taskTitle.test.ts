import { afterEach, describe, expect, it, vi } from 'vitest';

import { sessionTaskTitle } from './taskTitle';

describe('sessionTaskTitle', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('keeps the title the author or the server already has', () => {
    expect(sessionTaskTitle({ title: '按蓝图重写第一章', updated_at: '2026-12-12T08:00:00Z' })).toBe(
      '按蓝图重写第一章',
    );
  });

  it('gives an untitled session a date so two of them are distinguishable', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 20));
    expect(sessionTaskTitle({ title: '', updated_at: '2026-12-12T12:00:00Z' })).toBe(
      '未命名任务 · 12/12',
    );
    expect(sessionTaskTitle({ title: '   ', updated_at: '2026-12-12T12:00:00Z' })).toBe(
      '未命名任务 · 12/12',
    );
  });

  it('includes the year for older conversations', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2027, 0, 1));
    expect(sessionTaskTitle({ title: '', updated_at: '2026-12-12T12:00:00' })).toBe('未命名任务 · 2026/12/12');
  });

  it('does not invent a date when the server did not give one', () => {
    expect(sessionTaskTitle({ title: '', updated_at: '' })).toBe('未命名任务');
    expect(sessionTaskTitle({ title: '', updated_at: 'not-a-date' })).toBe('未命名任务');
  });
});
