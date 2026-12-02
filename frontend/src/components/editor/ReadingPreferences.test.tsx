import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it } from 'vitest';
import { ReadingPreferences } from './ReadingPreferences';
import { useWritingPreferences } from '../../state/writingPreferences';

beforeEach(() => { localStorage.clear(); useWritingPreferences.getState().reset(); });
it('排版设置按需展开，显式选择后保存在本机', () => {
  render(<ReadingPreferences />);
  const trigger = screen.getByRole('button', { name: '阅读偏好' });
  expect(trigger.closest('details')?.open).toBe(false);
  fireEvent.click(trigger);
  fireEvent.change(screen.getByRole('combobox', { name: '字号' }), { target: { value: '18' } });
  expect(useWritingPreferences.getState().preferences.fontSize).toBe(18);
  expect(JSON.parse(localStorage.getItem('storyide.writing-preferences.v1')!).fontSize).toBe(18);
});
