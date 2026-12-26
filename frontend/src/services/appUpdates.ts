export const PROJECT_GITHUB_URL = 'https://github.com/SZWzz/yanxu-story';
export const PROJECT_RELEASES_URL = `${PROJECT_GITHUB_URL}/releases`;
const LATEST_RELEASE_API = 'https://api.github.com/repos/SZWzz/yanxu-story/releases/latest';
const RELEASES_LIST_API = 'https://api.github.com/repos/SZWzz/yanxu-story/releases?per_page=20';

export type UpdateChannel = 'auto' | 'stable' | 'prerelease';
export type EffectiveUpdateChannel = 'stable' | 'prerelease';

export type AppUpdateResult =
  | { kind: 'available' | 'current' | 'ahead' | 'uncomparable'; latestVersion: string; releaseUrl: string; channel?: EffectiveUpdateChannel }
  | { kind: 'not-found'; channel?: EffectiveUpdateChannel }
  | { kind: 'failed'; message: string };

function parseVersion(value: string) {
  if (value.length > 100) return null;
  const trimmed = value.trim();
  const pep440Prerelease = /^([vV]?(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))-?(a|b|rc)(\d+)(\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/i.exec(trimmed);
  const normalized = pep440Prerelease
    ? `${pep440Prerelease[1]}-${pep440Prerelease[2].toLowerCase()}.${BigInt(pep440Prerelease[3]).toString()}${pep440Prerelease[4] ?? ''}`
    : trimmed;
  const match = /^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/.exec(normalized);
  if (!match) return null;
  const prerelease = match[4]?.split('.') ?? [];
  if (prerelease.some((part) => /^\d+$/.test(part) && part.length > 1 && part[0] === '0')) return null;
  return { numbers: match.slice(1, 4).map(BigInt), prerelease };
}

export function resolveUpdateChannel(channel: UpdateChannel, currentVersion: string): EffectiveUpdateChannel {
  if (channel === 'stable' || channel === 'prerelease') return channel;
  const parsed = parseVersion(currentVersion);
  return parsed && parsed.prerelease.length > 0 ? 'prerelease' : 'stable';
}

/** SemVer precedence, including prerelease identifiers; build metadata does not affect order. */
export function compareAppVersions(left: string, right: string): -1 | 0 | 1 | null {
  const a = parseVersion(left);
  const b = parseVersion(right);
  if (!a || !b) return null;
  for (let index = 0; index < 3; index += 1) {
    if (a.numbers[index] !== b.numbers[index]) return a.numbers[index] < b.numbers[index] ? -1 : 1;
  }
  if (!a.prerelease.length && !b.prerelease.length) return 0;
  if (!a.prerelease.length) return 1;
  if (!b.prerelease.length) return -1;
  for (let index = 0; index < Math.max(a.prerelease.length, b.prerelease.length); index += 1) {
    const x = a.prerelease[index];
    const y = b.prerelease[index];
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    if (x === y) continue;
    const xNumeric = /^\d+$/.test(x);
    const yNumeric = /^\d+$/.test(y);
    if (xNumeric && yNumeric) return BigInt(x) < BigInt(y) ? -1 : 1;
    if (xNumeric !== yNumeric) return xNumeric ? -1 : 1;
    return x < y ? -1 : 1;
  }
  return 0;
}

/** Public release lookup only: no project data, credentials or browser referrer leave the app. */
export async function checkForAppUpdates(
  currentVersion: string,
  signal?: AbortSignal,
  options?: { channel?: UpdateChannel },
): Promise<AppUpdateResult> {
  const effectiveChannel = resolveUpdateChannel(options?.channel ?? 'auto', currentVersion);
  const endpoint = effectiveChannel === 'prerelease' ? RELEASES_LIST_API : LATEST_RELEASE_API;
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  signal?.addEventListener('abort', abort, { once: true });
  if (signal?.aborted) controller.abort();
  const timeout = setTimeout(() => { timedOut = true; controller.abort(); }, 12_000);
  try {
    const response = await fetch(endpoint, {
      credentials: 'omit',
      referrerPolicy: 'no-referrer',
      headers: { accept: 'application/vnd.github+json' },
      signal: controller.signal,
    });
    if (response.status === 404) return { kind: 'not-found', channel: effectiveChannel };
    if (response.status === 403 || response.status === 429) {
      return { kind: 'failed', message: 'GitHub 暂时限制了查询，请稍后重试。' };
    }
    if (!response.ok) return { kind: 'failed', message: '发布信息暂时无法读取，请稍后重试。' };
    const body: unknown = await response.json();
    let release: { tag_name?: unknown; draft?: unknown; prerelease?: unknown } | null = null;
    if (effectiveChannel === 'prerelease') {
      if (!Array.isArray(body)) {
        return { kind: 'failed', message: '发布信息格式无法识别，请前往发布页查看。' };
      }
      const candidates = body.filter((item): item is { tag_name: string; draft: false; prerelease: true } => (
        Boolean(item)
        && typeof item === 'object'
        && typeof (item as { tag_name?: unknown }).tag_name === 'string'
        && (item as { tag_name: string }).tag_name.trim().length > 0
        && (item as { tag_name: string }).tag_name.length <= 100
        && (item as { draft?: unknown }).draft === false
        && (item as { prerelease?: unknown }).prerelease === true
      ));
      if (!candidates.length) return { kind: 'not-found', channel: effectiveChannel };
      let best = candidates[0];
      for (let i = 1; i < candidates.length; i += 1) {
        if (compareAppVersions(candidates[i].tag_name, best.tag_name) === 1) best = candidates[i];
      }
      release = best;
    } else {
      release = body as { tag_name?: unknown; draft?: unknown; prerelease?: unknown } | null;
      if (!release || typeof release.tag_name !== 'string' || !release.tag_name.trim()
        || release.tag_name.length > 100 || release.draft !== false || release.prerelease !== false) {
        return { kind: 'failed', message: '发布信息格式无法识别，请前往发布页查看。' };
      }
    }
    const tag = (release.tag_name as string).trim();
    const comparison = compareAppVersions(currentVersion, tag);
    return {
      kind: comparison === null ? 'uncomparable' : comparison < 0 ? 'available' : comparison > 0 ? 'ahead' : 'current',
      latestVersion: tag,
      releaseUrl: `${PROJECT_RELEASES_URL}/tag/${encodeURIComponent(tag)}`,
      ...(effectiveChannel === 'prerelease' ? { channel: effectiveChannel } : {}),
    };
  } catch {
    return { kind: 'failed', message: timedOut ? '检查更新超时，请稍后重试。' : '无法连接 GitHub，请检查网络后重试。' };
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abort);
  }
}
