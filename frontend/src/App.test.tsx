import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import type { DesktopBridge } from './services/desktop';

vi.mock('./services/config', () => ({
  fetchAppConfig: vi.fn().mockResolvedValue({
    kind: 'ok',
    config: {
      name: 'Yanxu Story',
      version: '0.6.3-a2',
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
  delete window.yanxuDesktop;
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
