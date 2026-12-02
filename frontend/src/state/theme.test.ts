import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useThemeStore } from './theme';

const root = document.documentElement;

beforeEach(() => {
  localStorage.clear();
  root.classList.remove('dark');
  delete root.dataset.theme;
  useThemeStore.setState({ theme: 'light' });
});

/** 给 jsdom 造一个能改口的 matchMedia：它默认根本没有这个 API。 */
function stubMatchMedia(initiallyDark: boolean) {
  const listeners = new Set<() => void>();
  const media = {
    matches: initiallyDark,
    addEventListener: (_: string, cb: () => void) => listeners.add(cb),
    removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
    set(value: boolean) {
      media.matches = value;
      for (const cb of listeners) cb();
    },
  };
  const previous = Object.getOwnPropertyDescriptor(window, 'matchMedia');
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => (query.includes('prefers-color-scheme') ? media : { matches: false, addEventListener() {}, removeEventListener() {} }),
  });
  return {
    media,
    restore: () => {
      if (previous) Object.defineProperty(window, 'matchMedia', previous);
      else delete (window as unknown as { matchMedia?: unknown }).matchMedia;
    },
  };
}

describe('theme preference', () => {
  it('boots light and leaves no dark class behind', () => {
    root.classList.add('dark');
    expect(useThemeStore.getState().hydrate()).toBe('light');
    expect(root.classList.contains('dark')).toBe(false);
  });

  it('跟随系统：没有已存偏好时读操作系统的深浅，并且换系统设置就当场跟着换', () => {
    const stub = stubMatchMedia(true);
    try {
      useThemeStore.getState().hydrate();
      useThemeStore.getState().setTheme('system');
      expect(root.classList.contains('dark')).toBe(true);
      // 存的是「跟随系统」这个选择本身，不是它当下解析出的颜色 —— 否则下次开机就变成硬编码深色。
      expect(localStorage.getItem('storyide.theme.v1')).toBe('system');

      stub.media.set(false);
      expect(root.classList.contains('dark')).toBe(false);
    } finally {
      stub.restore();
    }
  });

  it('跟随系统在没有 matchMedia 的环境里退回浅色，而不是抛', () => {
    const previous = Object.getOwnPropertyDescriptor(window, 'matchMedia');
    Object.defineProperty(window, 'matchMedia', { configurable: true, writable: true, value: undefined });
    try {
      useThemeStore.getState().hydrate();
      expect(() => useThemeStore.getState().setTheme('system')).not.toThrow();
      expect(root.classList.contains('dark')).toBe(false);
    } finally {
      if (previous) Object.defineProperty(window, 'matchMedia', previous);
    }
  });

  it('服务端 defaultTheme 只在作者没存过偏好时说话', () => {
    stubMatchMedia(false);
    useThemeStore.getState().applyServerDefault('storyide-dark');
    expect(root.classList.contains('dark')).toBe(true);
    // 它是一次预置，不是一条偏好：不许替作者写下任何东西。
    expect(localStorage.getItem('storyide.theme.v1')).toBeNull();

    useThemeStore.getState().setTheme('light');
    useThemeStore.getState().applyServerDefault('storyide-dark');
    expect(root.classList.contains('dark')).toBe(false);

    // 服务端那一格有两种合法写法：主题 id（storyide-dark）或裸的 dark（后端兜底是 'light'）。
    useThemeStore.setState({ theme: 'light', resolved: 'light' });
    localStorage.clear();
    useThemeStore.getState().applyServerDefault('dark');
    expect(root.classList.contains('dark')).toBe(true);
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

it('restores the desktop appearance on a fresh sidecar origin and syncs an explicit choice', async () => {
  const setTheme = vi.fn(async () => ({ kind: 'saved' }));
  window.yanxuDesktop = { isDesktop: true, getStatus: async () => ({ theme: 'dark' }), setTheme } as unknown as Window['yanxuDesktop'];
  try {
    useThemeStore.getState().hydrate();
    await vi.waitFor(() => expect(useThemeStore.getState().resolved).toBe('dark'));
    useThemeStore.getState().applyServerDefault('light');
    expect(useThemeStore.getState().resolved).toBe('dark');
    useThemeStore.getState().setTheme('system');
    await vi.waitFor(() => expect(setTheme).toHaveBeenCalledWith('system'));
  } finally { delete window.yanxuDesktop; }
});

it('ignores a late desktop appearance after the author makes a new choice', async () => {
  let finish!: (status: unknown) => void;
  window.yanxuDesktop = { isDesktop: true, getStatus: () => new Promise(resolve => { finish = resolve; }), setTheme: async () => ({ kind: 'saved' }) } as unknown as Window['yanxuDesktop'];
  try {
    useThemeStore.getState().hydrate();
    useThemeStore.getState().setTheme('light');
    finish({ theme: 'dark' });
    await Promise.resolve();
    expect(useThemeStore.getState().resolved).toBe('light');
  } finally { delete window.yanxuDesktop; }
});

it('paints the desktop snapshot immediately while its async status is still pending', () => {
  window.yanxuDesktop = { isDesktop: true, initialTheme: 'dark', getStatus: () => new Promise(() => {}) } as unknown as Window['yanxuDesktop'];
  try {
    expect(useThemeStore.getState().hydrate()).toBe('dark');
    expect(root.dataset.theme).toBe('storyide-dark');
  } finally { delete window.yanxuDesktop; }
});

it('refreshes the document appearance hint when the author changes theme', () => {
  window.yanxuDesktop = { isDesktop: true, initialTheme: 'dark', getStatus: async () => ({ theme: 'dark' }), setTheme: async () => ({ kind: 'saved' }) } as unknown as Window['yanxuDesktop'];
  try {
    useThemeStore.getState().setTheme('light');
    expect(new URL(location.href).searchParams.get('desktopTheme')).toBe('light');
  } finally { delete window.yanxuDesktop; }
});
