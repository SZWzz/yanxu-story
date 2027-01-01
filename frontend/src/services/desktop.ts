/**
 * The Electron shell's narrow bridge.
 *
 * In the browser there is no bridge at all: `desktopBridge()` returns null and
 * every caller must fall back to what the HTTP API reports. Nothing here accepts
 * or returns a filesystem path chosen by the page — the shell owns folder choice.
 */

export type DesktopPhase = 'booting' | 'first-run' | 'starting' | 'ready' | 'stopping' | 'error';

export interface DesktopError {
  code: string;
  message: string;
  detail: string;
}

export interface DesktopStatus {
  phase: DesktopPhase;
  isPackaged: boolean;
  platform: string;
  workspaceRoot: string | null;
  defaultWorkspaceRoot: string | null;
  hadExistingVault: boolean;
  serverOrigin: string | null;
  port: number | null;
  notice: string;
  error: DesktopError | null;
  theme?: 'light' | 'dark' | 'system' | null;
}

export interface DesktopCommandResult {
  kind: string;
  status: DesktopStatus;
  detail?: string;
}

export const UNKNOWN_WORKSPACE_SWITCH = '无法确认是否已切换工作区。请重新打开砚叙，核对存储位置。';

export function workspaceSwitchIssue(result: DesktopCommandResult): string | null {
  if (result.kind === 'switched' && result.status?.phase === 'ready' && result.status.workspaceRoot) return null;
  if (result.kind === 'refused') return result.detail || result.status?.error?.message || '这个位置不能用作工作区。';
  return result.status?.error?.message || UNKNOWN_WORKSPACE_SWITCH;
}

export type DesktopUpdateChannel = 'auto' | 'stable' | 'prerelease';
export type DesktopUpdatePhase =
  | 'idle'
  | 'checking'
  | 'available'
  | 'current'
  | 'ahead'
  | 'not-found'
  | 'downloading'
  | 'downloaded'
  | 'error';

export interface DesktopUpdateState {
  phase: DesktopUpdatePhase;
  currentVersion: string;
  platform: string;
  arch: string;
  channel: DesktopUpdateChannel;
  effectiveChannel: 'stable' | 'prerelease';
  autoCheck: boolean;
  latestVersion: string | null;
  releaseUrl: string | null;
  assetName: string | null;
  assetSize: number | null;
  hasChecksum: boolean;
  sha256: string | null;
  downloadedBytes: number;
  totalBytes: number;
  progress: number;
  verified: boolean;
  errorCode: string | null;
  message: string;
  checkedAt: number | null;
}

export interface DesktopBridge {
  isDesktop: true;
  platform: string;
  getStatus(): Promise<DesktopStatus>;
  initialTheme?: 'light' | 'dark' | 'system' | null;
  setTheme?(theme: 'light' | 'dark' | 'system'): Promise<{ kind: string }>;
  getUpdateState?(): Promise<DesktopUpdateState | null>;
  checkForUpdates?(options?: { channel?: DesktopUpdateChannel }): Promise<DesktopUpdateState>;
  downloadUpdate?(): Promise<DesktopUpdateState>;
  cancelUpdateDownload?(): Promise<{ kind: string }>;
  openDownloadedUpdate?(): Promise<{ kind: string; message?: string }>;
  setUpdatePreferences?(prefs: { autoCheck?: boolean; channel?: DesktopUpdateChannel }): Promise<{ kind: string; state: DesktopUpdateState | null }>;
  confirmDefaultWorkspace(): Promise<DesktopCommandResult>;
  chooseWorkspace(): Promise<DesktopCommandResult>;
  switchWorkspace(): Promise<DesktopCommandResult>;
  restartServer(): Promise<DesktopCommandResult>;
  retryBoot(): Promise<DesktopCommandResult>;
  revealWorkspace(): Promise<{ kind: string; detail?: string }>;
  quit(): Promise<{ kind: string }>;
  onStatus(callback: (status: DesktopStatus) => void): () => void;
  onUpdate?(callback: (state: DesktopUpdateState) => void): () => void;
}

declare global {
  interface Window {
    yanxuDesktop?: DesktopBridge;
  }
}

export function desktopBridge(): DesktopBridge | null {
  if (typeof window === 'undefined') return null;
  const bridge = window.yanxuDesktop;
  return bridge && bridge.isDesktop === true ? bridge : null;
}

export function isDesktopShell(): boolean {
  return desktopBridge() !== null;
}

export function isMacDesktopShell(): boolean {
  return desktopBridge()?.platform === 'darwin';
}

/** Human-readable phase labels; every phase is a state, never a silent spinner. */
export function desktopPhaseLabel(phase: DesktopPhase): string {
  switch (phase) {
    case 'booting':
      return '正在准备';
    case 'first-run':
      return '等待选择工作区';
    case 'starting':
      return '正在启动本地服务';
    case 'ready':
      return '运行中';
    case 'stopping':
      return '正在停止';
    case 'error':
      return '未启动';
    default:
      return '未知状态';
  }
}
