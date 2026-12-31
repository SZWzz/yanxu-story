import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { useAgentStore } from './state/agent';
import * as agent from './services/agent';
import type { DesktopBridge } from './services/desktop';

vi.mock('./services/config', () => ({
  fetchAppConfig: vi.fn().mockResolvedValue({
    kind: 'ok',
    config: {
      name: 'Yanxu Story',
      version: '0.6.3',
      authentication: { enabled: false },
      story: { projectId: 'default' },
      defaultTheme: 'light',
      licenseEnforced: false,
    },
  }),
}));

vi.mock('./services/projects', () => ({
  fetchProjectCatalog: vi.fn().mockResolvedValue({
    kind: 'ok',
    catalog: { projects: [], unclaimed: [] },
  }),
  invalidateProjectCatalog: vi.fn(),
}));

vi.mock('./shell/ProjectShell', () => ({
  ProjectShell: () => <div data-testid="project-shell" />,
}));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete window.yanxuDesktop;
});

it('切去第三章后自动核对后台第二章，保留筛选、分页与当前会话，完成后停止读取', async () => {
  vi.useFakeTimers();
  const second = {
    project_id: 'default', id: 'two', title: '第二章', agent_id: 'writer', context: {}, authorization_mode: 'ask',
    chapter_id: 'ch2', created_at: '', updated_at: '', archived: false, attention: 'running',
  } as const;
  const third = { ...second, id: 'three', title: '第三章', chapter_id: 'ch3' };
  const fetch = vi.spyOn(agent, 'fetchSessionPage').mockResolvedValueOnce({
    kind: 'ok', sessions: [second, third], hasMore: true, nextCursor: 'page2',
  }).mockResolvedValue({
    kind: 'ok', sessions: [{ ...second, attention: null }, { ...third, attention: 'failed' }], hasMore: false, nextCursor: null,
  });
  await act(async () => { render(<App />); });
  act(() => useAgentStore.setState({ activeSessionId: 'three', search: '章' }));
  await act(async () => vi.advanceTimersByTimeAsync(10_000));
  const state = useAgentStore.getState();
  expect(state.sessions).toEqual([{ ...second, attention: null }, third]);
  expect(state).toMatchObject({ status: 'ready', activeSessionId: 'three', search: '章', hasMore: true, nextCursor: 'page2' });
  const reads = fetch.mock.calls.length;
  await act(async () => vi.advanceTimersByTimeAsync(20_000));
  expect(fetch).toHaveBeenCalledTimes(reads);
});

describe('App macOS desktop titlebar inset', () => {
  it('renders a draggable titlebar strip above the workspace on macOS desktop', async () => {
    window.yanxuDesktop = {
      isDesktop: true,
      platform: 'darwin',
      getStatus: async () => ({ phase: 'ready', platform: 'darwin' }),
      onStatus: () => () => {},
    } as unknown as DesktopBridge;

    render(<App />);
    expect(await screen.findByTestId('project-shell')).toBeTruthy();
    const strip = screen.getByTestId('mac-titlebar-drag');
    expect(strip.className).toContain('mac-titlebar-drag');
  });

  it('does not render a titlebar strip on browser or non-macOS desktop shells', async () => {
    render(<App />);
    expect(await screen.findByTestId('project-shell')).toBeTruthy();
    expect(screen.queryByTestId('mac-titlebar-drag')).toBeNull();

    cleanup();
    window.yanxuDesktop = {
      isDesktop: true,
      platform: 'win32',
      getStatus: async () => ({ phase: 'ready', platform: 'win32' }),
      onStatus: () => () => {},
    } as unknown as DesktopBridge;

    render(<App />);
    expect(await screen.findByTestId('project-shell')).toBeTruthy();
    expect(screen.queryByTestId('mac-titlebar-drag')).toBeNull();
  });
});
