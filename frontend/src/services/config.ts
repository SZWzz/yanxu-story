/** Typed client for `GET /api/config`, whose shape is fixed by the backend. */

export interface AppConfig {
  name: string;
  version: string;
  /** Installed distribution metadata; older servers may omit it. */
  harnessVersion?: string | null;
  /**
   * 后端源码在进程启动之后改过（P0-3）。旧服务器没有这一格 —— 缺省按「不旧」处理，
   * 因为一个可能误报的横幅比一个永远不出现的横幅更糟。
   */
  codeStale?: boolean;
  /** 为什么算旧（人话）。`codeStale` 为假时为空。 */
  codeStaleDetail?: string;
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
  /**
   * 本机买断授权（P1-T02/T03）。`licenseEnforced` 为假时前端不得显示任何"已锁定"：
   * 闸门没开就还按免费档的全部入口工作。旧服务器没有这三格，按"未开启/免费档"处理。
   */
  licenseState?: 'none' | 'active' | 'invalid';
  licensePlan?: string;
  licenseEnforced?: boolean;
  /**
   * Account-service mode. `configured` means this workspace requires a NAS sign-in;
   * `signedIn` is a local fact (the refresh token is on this machine), never a claim
   * that the NAS is reachable right now. Older servers omit the key.
   */
  identity?: {
    configured: boolean;
    signedIn: boolean;
    email: string;
    displayName: string;
  };
}

export type ConfigResult =
  | { kind: 'ok'; config: AppConfig }
  | { kind: 'unauthorized' }
  | { kind: 'ui_not_built' }
  | { kind: 'unreachable'; detail: string };

export interface HealthReport {
  status: string;
  version?: string;
  harness?: { ok?: boolean; installed?: string | null; detail?: string };
  code?: { stale?: boolean; detail?: string };
  backup?: {
    age_seconds?: number | null;
    stale?: boolean | null;
    max_age_seconds?: number;
    detail?: string;
  };
}

export type HealthResult =
  | { kind: 'ok'; health: HealthReport }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

/** Read `/health`; a degraded service is still a successful read, not a failure. */
export async function fetchHealth(signal?: AbortSignal): Promise<HealthResult> {
  let response: Response;
  try {
    response = await fetch('/health', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const body = await response.json().catch(() => null) as Record<string, unknown> | null;
  if (!response.ok || !body || typeof body.status !== 'string') {
    return { kind: 'failed', detail: `http_${response.status}` };
  }
  return { kind: 'ok', health: body as unknown as HealthReport };
}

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
