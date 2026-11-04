/** Typed client for `GET /api/config`, whose shape is fixed by the backend. */

export interface AppConfig {
  name: string;
  version: string;
  /** Installed distribution metadata; older servers may omit it. */
  harnessVersion?: string | null;
  /** Absolute vault root reported by the backend; the folder projects are written into. */
  workspaceRoot: string;
  searchEnabled: boolean;
  demoMode: boolean;
  alreadyDonated: boolean;
  autosaveDelayMs: number;
  defaultTheme: string;
  uploadMaxNoteMb: number;
  sharePublicOrigin: string;
  story: {
    projectId: string;
    proposalsRequireReview: boolean;
    schemaVersion: number;
  };
  authentication: {
    enabled: boolean;
  };
}

export type ConfigResult =
  | { kind: 'ok'; config: AppConfig }
  | { kind: 'unauthorized' }
  | { kind: 'ui_not_built' }
  | { kind: 'unreachable'; detail: string };

/**
 * Never resolves to a fabricated config: every failure branch is a distinct
 * outcome the UI has to render, because a spinner that quietly turns into a
 * default screen is how an offline workspace looks healthy.
 */
export async function fetchAppConfig(signal?: AbortSignal): Promise<ConfigResult> {
  let response: Response;
  try {
    response = await fetch('/api/config', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'unreachable', detail: 'network' };
  }

  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (isUiNotBuilt(body)) return { kind: 'ui_not_built' };
    return { kind: 'unreachable', detail: `http ${response.status}` };
  }
  if (!isAppConfig(body)) return { kind: 'unreachable', detail: 'malformed config payload' };

  return { kind: 'ok', config: body };
}

function isAppConfig(value: unknown): value is AppConfig {
  if (typeof value !== 'object' || value === null) return false;
  const candidate = value as Partial<AppConfig>;
  return (
    typeof candidate.name === 'string' &&
    typeof candidate.version === 'string' &&
    // 工作区位置是界面要显示的事实；缺了它宁可报「malformed」，也不显示一个猜的路径。
    typeof candidate.workspaceRoot === 'string' &&
    typeof candidate.story?.projectId === 'string' &&
    typeof candidate.authentication?.enabled === 'boolean'
  );
}

function isUiNotBuilt(value: unknown): boolean {
  return (
    typeof value === 'object' && value !== null && (value as { code?: unknown }).code === 'ui_not_built'
  );
}
