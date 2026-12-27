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

it('支持切换浏览器拼写检查与格式工具栏（默认均关闭）', () => {
  render(<ReadingPreferences />);
  fireEvent.click(screen.getByRole('button', { name: '阅读偏好' }));
  const spellcheck = screen.getByRole('checkbox', { name: '浏览器拼写检查' }) as HTMLInputElement;
  const toolbar = screen.getByRole('checkbox', { name: '格式工具栏' }) as HTMLInputElement;
  expect(spellcheck.checked).toBe(false);
  expect(toolbar.checked).toBe(false);

  fireEvent.click(spellcheck);
  fireEvent.click(toolbar);
  expect(useWritingPreferences.getState().preferences.spellcheck).toBe(true);
  expect(useWritingPreferences.getState().preferences.showFormatToolbar).toBe(true);
});
