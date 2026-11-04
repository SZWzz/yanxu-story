import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { MaterialSearchField } from './MaterialSearchField';

afterEach(() => { vi.useRealTimers(); });

it('等待中文输入法结束再搜索，回车不提交输入法的中间内容', () => {
  vi.useFakeTimers();
  const onSearch = vi.fn();
  render(<MaterialSearchField value="" onSearch={onSearch} />);
  const input = screen.getByRole('textbox', { name: '搜索设定' });
  fireEvent.compositionStart(input);
  fireEvent.change(input, { target: { value: '顾' } });
  fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
  act(() => { vi.advanceTimersByTime(400); });
  expect(onSearch).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: '顾宁' } });
  fireEvent.compositionEnd(input);
  act(() => { vi.advanceTimersByTime(250); });
  expect(onSearch).toHaveBeenCalledExactlyOnceWith('顾宁');
});

it('离开资料库会取消尚未发出的搜索', () => {
  vi.useFakeTimers();
  const onSearch = vi.fn();
  const { unmount } = render(<MaterialSearchField value="" onSearch={onSearch} />);
  fireEvent.change(screen.getByRole('textbox', { name: '搜索设定' }), { target: { value: '旧项目' } });
  unmount();
  act(() => { vi.advanceTimersByTime(500); });
  expect(onSearch).not.toHaveBeenCalled();
});
