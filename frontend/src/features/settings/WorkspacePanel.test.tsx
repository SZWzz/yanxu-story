import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspacePanel } from './WorkspacePanel';
import { fetchAppConfig, fetchHealth, type AppConfig } from '../../services/config';
import { fetchProjectCatalog, invalidateProjectCatalog } from '../../services/projects';
import * as backupApi from '../../services/backups';
import type { DesktopBridge, DesktopStatus } from '../../services/desktop';

vi.mock('../../services/config', () => ({ fetchAppConfig: vi.fn(), fetchHealth: vi.fn() }));
vi.mock('../../services/projects', () => ({ fetchProjectCatalog: vi.fn(), invalidateProjectCatalog: vi.fn() }));

const snapshot = {
  filename: 'alpha-old.zip',
  path: 'D:\\author\\.storyide\\backups\\alpha-old.zip',
  sizeBytes: 2048,
  createdAt: '2026-12-25T10:00:00Z',
  projectMatch: true,
};

const config: AppConfig = {
  name: 'Yanxu Story',
  version: '0.6.3',
  workspaceRoot: '/Users/author/Documents/Yanxu Story',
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
    workspaceRoot: '/Users/author/Documents/Yanxu Story',
    defaultWorkspaceRoot: '/Users/author/Documents/Yanxu Story',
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
  vi.mocked(invalidateProjectCatalog).mockReset();
  vi.spyOn(backupApi, 'fetchProjectBackups').mockResolvedValue({ kind: 'ok', backups: [snapshot] });
  vi.mocked(fetchAppConfig).mockReset().mockResolvedValue({ kind: 'ok', config });
  vi.mocked(fetchHealth).mockReset().mockResolvedValue({
    kind: 'ok',
    health: {
      status: 'healthy',
      version: '0.6.3',
      harness: { ok: true, installed: '0.6.0a1' },
      code: { stale: false },
      backup: { age_seconds: 3600, stale: false },
    },
  });
  vi.mocked(fetchProjectCatalog).mockReset().mockResolvedValue({
    kind: 'ok',
    catalog: { projects: [], unclaimed: [] },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  delete window.yanxuDesktop;
});

describe('WorkspacePanel', () => {
  it('shows workspace overview counts and service health', async () => {
    vi.mocked(fetchProjectCatalog).mockResolvedValue({
      kind: 'ok',
      catalog: {
        projects: [
          { id: 'alpha', name: 'Alpha', description: '', isImplicit: false, conversations: 2, documents: 3 },
          { id: 'beta', name: 'Beta', description: '', isImplicit: false, conversations: 1, documents: 4 },
        ],
        unclaimed: [{ id: 'default', hasStoryData: true, conversations: 1, documents: 2 }],
      },
    });
    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-project-count')).textContent).toContain('2');
    expect(screen.getByTestId('workspace-document-count').textContent).toContain('9');
    expect(screen.getByTestId('workspace-conversation-count').textContent).toContain('4');
    expect((await screen.findByTestId('workspace-health-status')).textContent).toContain('正常');
    expect(screen.getByText('0.6.3')).toBeTruthy();
    expect(screen.getByText('0.6.0a1')).toBeTruthy();
  });

  it('shows degraded service and stale backup as warnings', async () => {
    vi.mocked(fetchHealth).mockResolvedValue({
      kind: 'ok',
      health: {
        status: 'degraded',
        version: '0.6.3',
        code: { stale: true },
        backup: { age_seconds: 90000, stale: true },
      },
    });
    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-health-status')).textContent).toContain('部分功能受限');
    expect(screen.getByText(/需要备份/)).toBeTruthy();
    expect(screen.getByText(/发现程序更新，请重启本地服务/)).toBeTruthy();
  });

  it('shows the absolute location the backend reports, in the browser too', async () => {
    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-root')).textContent).toContain(
      '/Users/author/Documents/Yanxu Story',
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

  it('桌面工作区临时可用时保留位置未保存的提示，迟到的启动快照不覆盖实时状态', async () => {
    const bridge = fakeBridge(desktopStatus());
    let resolve!: (value: DesktopStatus) => void;
    bridge.getStatus.mockReturnValueOnce(new Promise<DesktopStatus>(done => { resolve = done; }));
    window.yanxuDesktop = bridge as DesktopBridge;
    render(<WorkspacePanel />);
    const receive = bridge.onStatus.mock.calls[0][0];
    act(() => receive(desktopStatus({ notice: '本次可以使用这个文件夹，但未能保存位置。' })));
    await act(async () => resolve(desktopStatus({ phase: 'booting' })));
    expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('运行中');
    expect(screen.getByText(/未能保存位置/)).toBeTruthy();
  });

  it('桌面工作区服务没有启动时，切换和重启都不能显示为成功', async () => {
    const bridge = fakeBridge(desktopStatus());
    const failed = { kind: 'failed', status: desktopStatus({ phase: 'error',
      error: { code: 'sidecar-failed', message: '本地服务启动失败。', detail: '' },
    }) };
    bridge.switchWorkspace.mockResolvedValueOnce(failed);
    bridge.restartServer.mockResolvedValueOnce(failed);
    window.yanxuDesktop = bridge as DesktopBridge;
    render(<WorkspacePanel />);
    fireEvent.click(await screen.findByTestId('workspace-switch'));
    expect((await screen.findByTestId('workspace-notice')).textContent).toContain('本地服务启动失败');
    fireEvent.click(screen.getByTestId('workspace-restart-engine'));
    await waitFor(() => expect(bridge.restartServer).toHaveBeenCalledOnce());
    expect((await screen.findByTestId('workspace-notice')).textContent).toContain('本地服务启动失败');
  });

  it('桌面工作区通信断开时保留未知结果，不把切换推断为没有发生', async () => {
    const bridge = fakeBridge(desktopStatus());
    bridge.getStatus.mockRejectedValueOnce(new Error('IPC unavailable'));
    bridge.switchWorkspace.mockRejectedValueOnce(new Error('IPC closed'));
    bridge.revealWorkspace.mockRejectedValueOnce(new Error('IPC closed'));
    window.yanxuDesktop = bridge as DesktopBridge;
    render(<WorkspacePanel />);
    await screen.findByText(/无法读取桌面状态/);
    fireEvent.click(screen.getByTestId('workspace-switch'));
    expect((await screen.findByTestId('workspace-notice')).textContent).toMatch(/无法确认.*切换.*核对/);
    fireEvent.click(screen.getByRole('button', { name: '在文件管理器中打开' }));
    await screen.findByText(/无法打开这个文件夹/);
    fireEvent.click(screen.getByTestId('workspace-refresh'));
    await waitFor(() => expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('运行中'));
  });

  it('shows a crashed engine as a named error, not as a healthy workspace', async () => {
    const bridge = fakeBridge(
      desktopStatus({
        phase: 'error',
        error: { code: 'sidecar-exited', message: '本地服务已退出，工作区不再可用。', detail: 'code=1' },
      }),
    );
    window.yanxuDesktop = bridge as DesktopBridge;

    render(<WorkspacePanel />);

    expect((await screen.findByTestId('workspace-desktop-error')).textContent).toContain('本地服务已退出');
    expect(screen.getByTestId('workspace-desktop-status').textContent).toContain('未启动');
  });

  it('lets the author create a project backup and surfaces the relative archive path', async () => {
    const backups = await import('../../services/backups');
    const spy = vi.spyOn(backups, 'createProjectBackup').mockResolvedValue({
      kind: 'ok',
      path: snapshot.path,
      projectId: 'alpha',
    });
    render(<WorkspacePanel projectId="alpha" />);

    const button = await screen.findByRole('button', { name: '立即备份当前项目' });
    fireEvent.click(button);

    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    expect(spy).toHaveBeenCalledWith('alpha');
    expect((await screen.findByTestId('workspace-backup-notice')).textContent).toContain('.storyide/backups/');
    expect(screen.getByTestId('workspace-backup-notice').textContent).not.toContain('author');
    expect(fetchHealth).toHaveBeenCalledTimes(2);
    spy.mockRestore();
  });

  it('选择恢复或外部导入前即说明项目副本范围', async () => {
    render(<WorkspacePanel projectId="alpha" />);
    const area = await screen.findByTestId('workspace-backups');
    expect(area.textContent).toContain('文稿、故事资料和交付文件');
    expect(area.textContent).toContain('不会导入旧对话和授权记录');
  });

  it('恢复中锁定备份和目录切换，结果不明时提醒核对并收起确认表单', async () => {
    window.yanxuDesktop = fakeBridge(desktopStatus());
    let resolve!: (value: backupApi.RestoreBackupResult) => void;
    const restore = vi.spyOn(backupApi, 'restoreProjectBackup').mockImplementation(
      () => new Promise((finish) => { resolve = finish; }),
    );
    const switchTo = vi.fn();
    render(<WorkspacePanel projectId="alpha" onSwitchProject={switchTo} />);
    fireEvent.click(await screen.findByRole('button', { name: '恢复为新副本…' }));
    const name = screen.getByLabelText('新副本名称') as HTMLInputElement;
    expect(document.activeElement).toBe(name);
    fireEvent.change(name, { target: { value: '雾钟核对稿' } });
    fireEvent.click(screen.getByRole('button', { name: '确认恢复' }));
    expect(name.disabled).toBe(true);
    expect((screen.getByTestId('workspace-switch') as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId('workspace-backup-now') as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '导入外部备份…' }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => resolve({ kind: 'unconfirmed', detail: '无法确认恢复结果。请先刷新项目列表核对。' }));
    expect(restore).toHaveBeenCalledExactlyOnceWith('alpha', snapshot.path, '雾钟核对稿');
    expect(screen.getByRole('alert').textContent).toMatch(/^无法确认恢复结果/);
    expect(screen.queryByLabelText('新副本名称')).toBeNull();
    expect(screen.queryByText(/已恢复|立即切换/)).toBeNull();
    expect(switchTo).not.toHaveBeenCalled();
    expect(invalidateProjectCatalog).toHaveBeenCalled();
  });

  it('刷新时目标已失效就停止确认，迟到的列表不能覆盖新列表', async () => {
    let finish!: (value: backupApi.ListBackupsResult) => void;
    vi.mocked(backupApi.fetchProjectBackups)
      .mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValueOnce({ kind: 'ok', backups: [snapshot] })
      .mockResolvedValueOnce({ kind: 'ok', backups: [] });
    render(<WorkspacePanel projectId="alpha" />);
    fireEvent.click(screen.getByTestId('workspace-refresh'));
    await screen.findByText(snapshot.filename);
    await act(async () => finish({ kind: 'ok', backups: [] }));
    fireEvent.click(screen.getByRole('button', { name: '恢复为新副本…' }));
    fireEvent.click(screen.getByRole('button', { name: '刷新列表' }));
    await screen.findByText(/还没有备份/);
    expect(screen.queryByRole('button', { name: '确认恢复' })).toBeNull();
  });

  it('切换项目以后不显示旧的恢复目标，列表较长时能按文件名查找', async () => {
    vi.mocked(backupApi.fetchProjectBackups).mockResolvedValue({
      kind: 'ok',
      backups: Array.from({ length: 10 }, (_, i) => ({ ...snapshot, filename: `book-${i}.zip`, path: `/vault/book-${i}.zip` })),
    });
    const view = render(<WorkspacePanel projectId="alpha" />);
    const search = await screen.findByRole('searchbox', { name: '搜索备份' });
    fireEvent.change(search, { target: { value: 'book-9' } });
    expect(screen.queryByText('book-0.zip')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '恢复为新副本…' }));
    expect(screen.getByLabelText('新副本名称')).toBeTruthy();
    view.rerender(<WorkspacePanel projectId="beta" />);
    expect(screen.queryByLabelText('新副本名称')).toBeNull();
    expect(await screen.findByText('book-0.zip')).toBeTruthy();
  });

  it('offers switch button after restoring a backup and supports backup download/import', async () => {
    const backups = await import('../../services/backups');
    const onSwitchProject = vi.fn();
    vi.spyOn(backups, 'fetchProjectBackups').mockResolvedValue({
      kind: 'ok',
      backups: [{
        filename: 'alpha-old.zip',
        path: '/vault/.storyide/backups/alpha-old.zip',
        sizeBytes: 2048,
        createdAt: '2026-12-25T10:00:00Z',
        projectMatch: false,
      }],
    });
    vi.spyOn(backups, 'restoreProjectBackup').mockResolvedValue({
      kind: 'ok',
      targetPath: '/vault/.storyide/projects/alpha-restored/notes',
      restoredProjectId: 'alpha-restored',
      name: '恢复的甲书',
      path: '/vault/.storyide/projects/alpha-restored/notes',
    });

    render(<WorkspacePanel projectId="beta" onSwitchProject={onSwitchProject} />);
    expect(await screen.findByRole('link', { name: '下载' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '导入外部备份…' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '恢复为新副本…' }));
    fireEvent.click(screen.getByRole('button', { name: '确认恢复' }));

    const switchBtn = await screen.findByRole('button', { name: '立即切换到恢复的项目' });
    expect(invalidateProjectCatalog).toHaveBeenCalled();
    fireEvent.click(switchBtn);
    expect(onSwitchProject).toHaveBeenCalledWith('alpha-restored');
  });
});
