import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspacePanel } from './WorkspacePanel';
import { fetchAppConfig, type AppConfig } from '../../services/config';
import type { DesktopBridge, DesktopStatus } from '../../services/desktop';

vi.mock('../../services/config', () => ({ fetchAppConfig: vi.fn() }));

const config: AppConfig = {
  name: 'Yanxu Story',
  version: '0.6.3a2',
  workspaceRoot: '<HOME>/Documents/Yanxu Story',
  searchEnabled: true,
  demoMode: false,
  alreadyDonated: false,
  autosaveDelayMs: 500,
  defaultTheme: 'light',
  uploadMaxNoteMb: 10,
  sharePublicOrigin: '',
  story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 },
  authentication: { enabled: false },
};

function desktopStatus(overrides: Partial<DesktopStatus> = {}): DesktopStatus {
  return {
    phase: 'ready',
    isPackaged: true,
    platform: 'darwin',
    workspaceRoot: '<HOME>/Documents/Yanxu Story',
    defaultWorkspaceRoot: '<HOME>/Documents/Yanxu Story',
    hadExistingVault: true,
    serverOrigin: 'http://127.0.0.1:45001',
    port: 45001,
    notice: '',
    error: null,
    ...overrides,
  };
}

function fakeBridge(status: DesktopStatus) {
  const bridge = {
    isDesktop: true as const,
    platform: 'darwin',
    getStatus: vi.fn().mockResolvedValue(status),
    confirmDefaultWorkspace: vi.fn(),
    chooseWorkspace: vi.fn(),
    switchWorkspace: vi.fn().mockResolvedValue({ kind: 'canceled', status }),
    restartServer: vi.fn(),
    retryBoot: vi.fn(),
    revealWorkspace: vi.fn().mockResolvedValue({ kind: 'opened' }),
    quit: vi.fn(),
    onStatus: vi.fn().mockReturnValue(() => {}),
  };
  return bridge;
}

beforeEach(() => {
  vi.mocked(fetchAppConfig).mockReset().mockResolvedValue({ kind: 'ok', config });
});

afterEach(() => {
  delete window.yanxuDesktop;
});

describe('WorkspacePanel', () => {
  it('shows the absolute location the backend reports, in the browser too', async () => {
    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-root')).textContent).toContain(
      '<HOME>/Documents/Yanxu Story',
    );
    expect(screen.getByTestId('workspace-browser-note').textContent).toContain('NOTES_DIR');
    expect(screen.queryByTestId('workspace-switch')).toBeNull();
    expect(screen.getByText(/更换位置不会移动旧数据/)).toBeTruthy();
  });

  it('reports a failed read instead of inventing a path', async () => {
    vi.mocked(fetchAppConfig).mockResolvedValue({ kind: 'unreachable', detail: 'network' });

    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-root-failed')).textContent).toContain('读取工作区位置失败');
    expect(screen.queryByTestId('workspace-root')).toBeNull();
  });

  it('in the desktop shell shows the live phase and lets the author change location', async () => {
    const bridge = fakeBridge(desktopStatus());
    window.yanxuDesktop = bridge as DesktopBridge;

    render(<WorkspacePanel />);

    await waitFor(() =>
      expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('运行中'),
    );
    expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('已打开现有工作区');

    fireEvent.click(screen.getByTestId('workspace-switch'));

    await waitFor(() => expect(bridge.switchWorkspace).toHaveBeenCalledTimes(1));
    expect((await screen.findByTestId('workspace-notice')).textContent).toContain('已取消，工作区没有改变');
  });

  it('surfaces a refused switch with the main process reason', async () => {
    const bridge = fakeBridge(desktopStatus());
    bridge.switchWorkspace.mockResolvedValue({
      kind: 'refused',
      status: desktopStatus({
        phase: 'error',
        error: { code: 'workspace-not-writable', message: '/readonly 不可写，请换一个文件夹。', detail: '' },
      }),
    });
    window.yanxuDesktop = bridge as DesktopBridge;

    render(<WorkspacePanel />);
    fireEvent.click(await screen.findByTestId('workspace-switch'));

    expect((await screen.findByTestId('workspace-notice')).textContent).toContain('/readonly 不可写');
  });

  it('shows a crashed engine as a named error, not as a healthy workspace', async () => {
    const bridge = fakeBridge(
      desktopStatus({
        phase: 'error',
        error: { code: 'sidecar-exited', message: '本地引擎已退出，工作区不再可用。', detail: 'code=1' },
      }),
    );
    window.yanxuDesktop = bridge as DesktopBridge;

    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-desktop-error')).textContent).toContain('本地引擎已退出');
    expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('未启动');
  });
});
