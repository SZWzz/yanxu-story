'use strict';

// Keep version, channel and artifact decisions independent of the updater's
// networking, download state and Electron lifecycle.
const path = require('node:path');

const SHA256_RE = /^[0-9a-f]{64}$/i;

function parseVersion(value) {
  if (typeof value !== 'string' || value.length > 100) return null;
  const trimmed = value.trim();
  const pep440Prerelease = /^([vV]?(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))-?(a|b|rc)(\d+)(\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/i.exec(trimmed);
  const normalized = pep440Prerelease
    ? `${pep440Prerelease[1]}-${pep440Prerelease[2].toLowerCase()}.${BigInt(pep440Prerelease[3]).toString()}${pep440Prerelease[4] ?? ''}`
    : trimmed;
  const match = /^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/.exec(normalized);
  if (!match) return null;
  const prerelease = match[4] ? match[4].split('.') : [];
  if (prerelease.some((part) => /^\d+$/.test(part) && part.length > 1 && part[0] === '0')) return null;
  return { numbers: match.slice(1, 4).map(BigInt), prerelease };
}

function compareVersions(left, right) {
  return compareParsedVersions(parseVersion(left), parseVersion(right));
}

function compareParsedVersions(a, b) {
  if (!a || !b) return null;
  for (let i = 0; i < 3; i += 1) {
    if (a.numbers[i] !== b.numbers[i]) return a.numbers[i] < b.numbers[i] ? -1 : 1;
  }
  if (a.prerelease.length === 0 && b.prerelease.length === 0) return 0;
  if (a.prerelease.length === 0) return 1;
  if (b.prerelease.length === 0) return -1;
  for (let i = 0; i < Math.max(a.prerelease.length, b.prerelease.length); i += 1) {
    const x = a.prerelease[i];
    const y = b.prerelease[i];
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    if (x === y) continue;
    const xNum = /^\d+$/.test(x);
    const yNum = /^\d+$/.test(y);
    if (xNum && yNum) return BigInt(x) < BigInt(y) ? -1 : 1;
    if (xNum !== yNum) return xNum ? -1 : 1;
    return x < y ? -1 : 1;
  }
  return 0;
}

function resolveEffectiveChannel(channel, currentVersion) {
  if (channel === 'stable' || channel === 'prerelease') return channel;
  const parsed = parseVersion(currentVersion);
  return parsed && parsed.prerelease.length > 0 ? 'prerelease' : 'stable';
}

function selectReleaseForChannel(releases, effectiveChannel) {
  if (!Array.isArray(releases)) return null;
  const wantPrerelease = effectiveChannel === 'prerelease';
  const candidates = releases.filter((entry) => (
    entry
    && typeof entry === 'object'
    && typeof entry.tag_name === 'string'
    && entry.tag_name.trim().length > 0
    && entry.tag_name.length <= 100
    && entry.draft === false
    && entry.prerelease === wantPrerelease
  ));
  if (candidates.length === 0) return null;
  let best = null;
  let bestVersion = null;
  for (const candidate of candidates) {
    const version = parseVersion(candidate.tag_name);
    if (version && (!bestVersion || compareParsedVersions(version, bestVersion) === 1)) {
      best = candidate;
      bestVersion = version;
    }
  }
  // Keep the explicit "uncomparable" diagnostic if the whole channel has
  // non-version tags, without letting the first one mask a valid release.
  return best || candidates[0];
}

function parseArtifactManifest(text) {
  try {
    const raw = JSON.parse(String(text));
    if (!raw || typeof raw !== 'object' || !Array.isArray(raw.artifacts)) return null;
    const artifacts = raw.artifacts
      .filter((item) => (
        item
        && typeof item === 'object'
        && typeof item.file === 'string'
        && typeof item.sha256 === 'string'
        && SHA256_RE.test(item.sha256)
      ))
      .map((item) => ({
        file: item.file,
        basename: path.posix.basename(item.file.replace(/\\/g, '/')),
        bytes: Number.isFinite(item.bytes) ? Number(item.bytes) : null,
        sha256: item.sha256.toLowerCase(),
      }));
    return {
      platform: typeof raw.platform === 'string' ? raw.platform : null,
      arch: typeof raw.arch === 'string' ? raw.arch : null,
      signed: Boolean(raw.signed),
      artifacts,
    };
  } catch {
    return null;
  }
}

function extractDigestSha256(asset) {
  if (!asset || typeof asset.digest !== 'string') return null;
  const match = /^sha256:([0-9a-f]{64})$/i.exec(asset.digest.trim());
  return match ? match[1].toLowerCase() : null;
}

function preferredExtensionsForPlatform(platform) {
  if (platform === 'darwin') return ['.dmg', '.zip'];
  if (platform === 'win32') return ['.exe', '.zip'];
  return ['.zip'];
}

function assetMatchesTarget(name, platform, arch) {
  // "darwin-x64" also contains "win-". Compare complete platform tokens.
  const lower = name.toLowerCase();
  const tokens = lower.replace(/x86_64/g, 'x64').split(/[^a-z0-9]+/);
  const archMatches = tokens.includes(arch)
    || (arch === 'arm64' && tokens.includes('aarch64'))
    || (arch === 'x64' && tokens.includes('amd64'));
  if (!arch || !archMatches) return false;
  if (platform === 'darwin') {
    return lower.endsWith('.dmg') || tokens.some((t) => ['darwin', 'mac', 'macos'].includes(t));
  }
  if (platform === 'win32') {
    return lower.endsWith('.exe') || tokens.some((t) => ['win32', 'win', 'windows'].includes(t));
  }
  return platform === 'linux' && tokens.includes('linux');
}

function matchReleaseAsset(assets, { platform, arch, manifest }) {
  const list = Array.isArray(assets) ? assets.filter((item) => item && typeof item.name === 'string') : [];
  const manifestName = `artifact-manifest-${platform}-${arch}.json`;
  const manifestAsset = list.find((item) => item.name === manifestName) || null;
  const extensions = preferredExtensionsForPlatform(platform);

  let asset = null;
  for (const ext of extensions) {
    const match = list.find((item) => (
      item.name.toLowerCase().endsWith(ext)
      && assetMatchesTarget(item.name, platform, arch)
    ));
    if (match) {
      asset = match;
      break;
    }
  }
  return { asset, sha256: assetChecksum(asset, { platform, arch, manifest }), manifestAsset };
}

function assetChecksum(asset, { platform, arch, manifest }) {
  if (!asset) return null;
  if (manifest && Array.isArray(manifest.artifacts)
    && (!manifest.platform || manifest.platform === platform)
    && (!manifest.arch || manifest.arch === arch)) {
    const exact = manifest.artifacts.find((entry) => entry.basename === asset.name);
    if (exact) return exact.sha256;
    const ext = path.posix.extname(asset.name).toLowerCase();
    // The release workflow renames the macOS DMG after writing its manifest.
    const sameExtAndSize = manifest.artifacts.filter((entry) => (
      path.posix.extname(entry.basename).toLowerCase() === ext
      && (entry.bytes === null || !Number.isFinite(asset.size) || entry.bytes === Number(asset.size))
    ));
    if (sameExtAndSize.length === 1) return sameExtAndSize[0].sha256;
  }
  return extractDigestSha256(asset);
}

module.exports = {
  SHA256_RE,
  assetChecksum,
  compareVersions,
  matchReleaseAsset,
  parseArtifactManifest,
  resolveEffectiveChannel,
  selectReleaseForChannel,
};
