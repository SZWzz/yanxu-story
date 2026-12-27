import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import type { DesktopBridge, DesktopUpdateState } from '../../services/desktop';
import { DesktopUpdateBanner } from './DesktopUpdateBanner';

afterEach(() => {
  delete window.yanxuDesktop;
});

function makeUpdateState(overrides: Partial<DesktopUpdateState> = {}): DesktopUpdateState {
  return {
    phase: 'available',
    currentVersion: '0.6.4-a1',
    platform: 'darwin',
    arch: 'arm64',
    channel: 'auto',
    effectiveChannel: 'prerelease',
    autoCheck: true,
    latestVersion: 'v0.6.5a1',
    releaseUrl: 'https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.5a1',
    assetName: 'Yanxu-Story-0.6.5-a1-darwin-arm64.dmg',
    assetSize: 1024 * 1024 * 100,
    hasChecksum: true,
    sha256: 'a'.repeat(64),
    downloadedBytes: 0,
    totalBytes: 1024 * 1024 * 100,
    progress: 0,
    verified: false,
    errorCode: null,
    message: '发现新版本 v0.6.5a1',
    checkedAt: Date.now(),
    ...overrides,
  };
}

it('renders nothing outside the desktop shell', () => {
  const { container } = render(<DesktopUpdateBanner />);
  expect(container.firstChild).toBeNull();
});

it('shows download trigger when a checksum-verified release is available and lets the author dismiss it', async () => {
  const downloadUpdate = vi.fn(async () => makeUpdateState({ phase: 'downloading' }));
  window.yanxuDesktop = {
    isDesktop: true,
    platform: 'darwin',
    getUpdateState: async () => makeUpdateState(),
    onUpdate: () => () => {},
    downloadUpdate,
  } as unknown as DesktopBridge;

  render(<DesktopUpdateBanner />);
  expect(await screen.findByText('发现新版本 v0.6.5a1')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '下载并校验' }));
  expect(downloadUpdate).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole('button', { name: '暂不' }));
  expect(screen.queryByTestId('desktop-update-banner')).toBeNull();
});

it('uses platform-specific install action after SHA-256 verification completes', async () => {
  const openDownloadedUpdate = vi.fn(async () => ({ kind: 'launched' }));
  window.yanxuDesktop = {
    isDesktop: true,
    platform: 'win32',
    getUpdateState: async () => makeUpdateState({ phase: 'downloaded', platform: 'win32', verified: true, progress: 1 }),
    onUpdate: () => () => {},
    openDownloadedUpdate,
  } as unknown as DesktopBridge;

  render(<DesktopUpdateBanner />);
  expect(await screen.findByText('新版本 v0.6.5a1 已就绪')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '退出并安装' }));
  expect(openDownloadedUpdate).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole('button', { name: '稍后提醒' }));
  expect(screen.queryByTestId('desktop-update-banner')).toBeNull();
});
