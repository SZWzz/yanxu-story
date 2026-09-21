import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useThemeStore } from './theme';

const root = document.documentElement;

beforeEach(() => {
  localStorage.clear();
  root.classList.remove('dark');
  delete root.dataset.theme;
  useThemeStore.setState({ theme: 'light' });
});

describe('theme preference', () => {
  it('boots light and leaves no dark class behind', () => {
    root.classList.add('dark');
    expect(useThemeStore.getState().hydrate()).toBe('light');
    expect(root.classList.contains('dark')).toBe(false);
  });

  it('the choice reaches the DOM and survives a reload', () => {
    useThemeStore.getState().setTheme('dark');
    expect(root.classList.contains('dark')).toBe(true);
    expect(localStorage.getItem('storyide.theme.v1')).toBe('dark');

    root.classList.remove('dark');
    expect(useThemeStore.getState().hydrate()).toBe('dark');
    expect(root.classList.contains('dark')).toBe(true);
  });

  it('an unreadable value falls back to light instead of leaving the page unstyled', () => {
    localStorage.setItem('storyide.theme.v1', 'neon');
    root.classList.add('dark');
    expect(useThemeStore.getState().hydrate()).toBe('light');
    expect(root.classList.contains('dark')).toBe(false);
  });

  it('a blocked storage still applies the choice for this session', () => {
    const setter = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota');
    });
    useThemeStore.getState().setTheme('dark');
    expect(root.classList.contains('dark')).toBe(true);
    setter.mockRestore();
  });
});
