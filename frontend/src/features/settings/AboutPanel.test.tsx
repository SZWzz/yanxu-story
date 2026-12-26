import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { fetchAppConfig, type AppConfig } from '../../services/config';
import type { DesktopBridge, DesktopUpdateState } from '../../services/desktop';
import { checkForAppUpdates, PROJECT_GITHUB_URL, PROJECT_RELEASES_URL, type AppUpdateResult } from '../../services/appUpdates';
import { AboutPanel } from './AboutPanel';

vi.mock('../../services/config', () => ({ fetchAppConfig: vi.fn() }));
vi.mock('../../services/appUpdates', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()), checkForAppUpdates: vi.fn(),
}));

const config: AppConfig = {
  name: 'Yanxu Story', workspaceRoot: '/tmp/yanxu-test-vault', version: '0.6.3a2', searchEnabled: true, demoMode: false, alreadyDonated: false,
  autosaveDelayMs: 500, defaultTheme: 'light', uploadMaxNoteMb: 10, sharePublicOrigin: '',
  story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 }, authentication: { enabled: false },
};

beforeEach(() => {
  delete window.yanxuDesktop;
  vi.mocked(fetchAppConfig).mockReset().mockResolvedValue({ kind: 'ok', config });
  vi.mocked(checkForAppUpdates).mockReset();
});

afterEach(() => {
  delete window.yanxuDesktop;
});

it('shows the runtime version and project links without checking for updates on open', async () => {
  vi.mocked(fetchAppConfig).mockResolvedValue({ kind: 'ok', config: { ...config, harnessVersion: '0.5.0a1' } });
  render(<AboutPanel />);
  expect(await screen.findByText('v0.6.3a2')).toBeTruthy();
  expect(screen.getByText('Harness 版本')).toBeTruthy();
  expect(screen.getByTestId('about-harness-version').textContent).toBe('v0.5.0a1');
  expect(screen.getByText('关于 Yanxu Story')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'GitHub · SZWzz/yanxu-story' }).getAttribute('href')).toBe(PROJECT_GITHUB_URL);
  expect(screen.getByRole('link', { name: '查看所有版本' }).getAttribute('href')).toBe(PROJECT_RELEASES_URL);
  expect(screen.getByRole('heading', { name: '本软件许可' })).toBeTruthy();
  expect(screen.getByRole('link', { name: '项目仓库' }).getAttribute('href')).toBe(`${PROJECT_GITHUB_URL}/blob/main/LICENSE`);
  expect(checkForAppUpdates).not.toHaveBeenCalled();
});

it('uses the installed Harness version returned by the server', async () => {
  vi.mocked(fetchAppConfig).mockResolvedValue({ kind: 'ok', config: { ...config, harnessVersion: ' v0.5.99a2 ' } });
  render(<AboutPanel />);
  await screen.findByText('v0.5.99a2');
  expect(screen.getByTestId('about-harness-version')).toHaveProperty('textContent', 'v0.5.99a2');
});

it.each([undefined, null, ''])('keeps the app version usable when Harness metadata is unavailable: %s', async (harnessVersion) => {
  vi.mocked(fetchAppConfig).mockResolvedValue({ kind: 'ok', config: { ...config, harnessVersion } });
  render(<AboutPanel />);
  await screen.findByText('v0.6.3a2');
  expect(screen.getByTestId('about-harness-version').textContent).toBe('暂时无法读取');
  expect(screen.getByRole('button', { name: '检查更新' })).toHaveProperty('disabled', false);
});

it.each([
  [{ kind: 'available', latestVersion: 'v0.7.0', releaseUrl: `${PROJECT_RELEASES_URL}/tag/v0.7.0` }, '发现新版本 v0.7.0'],
  [{ kind: 'current', latestVersion: 'v0.6.3a2', releaseUrl: `${PROJECT_RELEASES_URL}/tag/v0.6.3a2` }, '当前已是最新正式版本。'],
  [{ kind: 'not-found' }, '未找到可公开查询的正式版本'],
  [{ kind: 'failed', message: '无法连接 GitHub，请检查网络后重试。' }, '无法连接 GitHub'],
] satisfies Array<[AppUpdateResult, string]>)('shows the actual check result %#', async (result, message) => {
  vi.mocked(checkForAppUpdates).mockResolvedValue(result);
  render(<AboutPanel />);
  await screen.findByText('v0.6.3a2');
  fireEvent.click(screen.getByRole('button', { name: '检查更新' }));
  expect(await screen.findByText((content) => content.includes(message))).toBeTruthy();
  expect(checkForAppUpdates).toHaveBeenCalledWith('0.6.3a2', expect.any(AbortSignal), { channel: 'auto' });
});

it('keeps the check disabled while a request is in flight and aborts it on leaving', async () => {
  vi.mocked(checkForAppUpdates).mockImplementation(() => new Promise(() => {}));
  const { unmount } = render(<AboutPanel />);
  await screen.findByText('v0.6.3a2');
  fireEvent.click(screen.getByRole('button', { name: '检查更新' }));
  expect(screen.getByRole('button', { name: '正在检查…' })).toHaveProperty('disabled', true);
  const signal = vi.mocked(checkForAppUpdates).mock.calls[0][1]!;
  unmount();
  expect(signal.aborted).toBe(true);
});

it('can retry reading the version without inventing a default version', async () => {
  vi.mocked(fetchAppConfig).mockResolvedValueOnce({ kind: 'unreachable', detail: 'network' });
  render(<AboutPanel />);
  fireEvent.click(await screen.findByRole('button', { name: '重新读取版本' }));
  expect(await screen.findByText('v0.6.3a2')).toBeTruthy();
});

it('uses the desktop updater bridge for channel selection, auto-check toggle, and verified download', async () => {
  const baseState: DesktopUpdateState = {
    phase: 'available',
    currentVersion: '0.6.4-a1',
    platform: 'darwin',
    arch: 'arm64',
    channel: 'auto',
    effectiveChannel: 'prerelease',
    autoCheck: true,
    latestVersion: 'v0.6.5a1',
    releaseUrl: `${PROJECT_RELEASES_URL}/tag/v0.6.5a1`,
    assetName: 'Yanxu-Story-0.6.5-a1-darwin-arm64.dmg',
    assetSize: 1024 * 1024 * 50,
    hasChecksum: true,
    sha256: 'a'.repeat(64),
    downloadedBytes: 0,
    totalBytes: 1024 * 1024 * 50,
    progress: 0,
    verified: false,
    errorCode: null,
    message: '发现新版本 v0.6.5a1',
    checkedAt: Date.now(),
  };
  const setUpdatePreferences = vi.fn(async (prefs: { autoCheck?: boolean; channel?: 'auto' | 'stable' | 'prerelease' }) => ({
    kind: 'saved',
    state: { ...baseState, ...prefs },
  }));
  const downloadUpdate = vi.fn(async () => ({ ...baseState, phase: 'downloaded' as const, verified: true, progress: 1 }));
  window.yanxuDesktop = {
    isDesktop: true,
    platform: 'darwin',
    getUpdateState: async () => baseState,
    checkForUpdates: async () => baseState,
    downloadUpdate,
    setUpdatePreferences,
    onUpdate: () => () => {},
  } as unknown as DesktopBridge;

  render(<AboutPanel />);
  expect(await screen.findByText(/发现新版本 v0.6.5a1/)).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox', { name: '启动时静默检查更新' }));
  expect(setUpdatePreferences).toHaveBeenCalledWith({ autoCheck: false });
  fireEvent.change(screen.getByRole('combobox', { name: '更新通道' }), { target: { value: 'stable' } });
  expect(setUpdatePreferences).toHaveBeenCalledWith({ channel: 'stable' });
  fireEvent.click(screen.getByRole('button', { name: /下载并校验/ }));
  expect(downloadUpdate).toHaveBeenCalledTimes(1);
});
