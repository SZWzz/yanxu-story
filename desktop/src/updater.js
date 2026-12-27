'use strict';

/**
 * Certificate-free desktop updater for Yanxu Story.
 *
 * Scope (explicitly bounded):
 *  - checks GitHub Releases on `stable` or `prerelease` channels (`auto` follows
 *    whether the running version is itself a prerelease);
 *  - downloads the matching platform/arch installer into Electron's `userData/updates`
 *    directory over HTTPS from GitHub release hosts only;
 *  - requires a 64-char SHA-256 checksum (from `artifact-manifest-<platform>-<arch>.json`
 *    or GitHub's `asset.digest`) and refuses unverified or tampered bytes;
 *  - never disables OS security checks, never invokes `xattr`, and never silently
 *    overwrites a signed/unsigned macOS `.app` bundle;
 *  - on Windows `.exe`, stops the sidecar (and any child `llama-server`) before
 *    launching the verified NSIS installer and quitting;
 *  - on macOS opens the verified installer; on Linux reveals the archive.
 */

const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');

const PROJECT_GITHUB_URL = 'https://github.com/SZWzz/yanxu-story';
const PROJECT_RELEASES_URL = `${PROJECT_GITHUB_URL}/releases`;
const DEFAULT_RELEASES_API_URL = 'https://api.github.com/repos/SZWzz/yanxu-story/releases?per_page=20';

const ALLOWED_DOWNLOAD_HOSTS = Object.freeze([
  'github.com',
  'api.github.com',
  'objects.githubusercontent.com',
  'release-assets.githubusercontent.com',
]);

const MAX_REDIRECTS = 5;
const REQUEST_TIMEOUT_MS = 15_000;
const MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024; // 1 GiB hard ceiling
const VALID_CHANNELS = Object.freeze(['auto', 'stable', 'prerelease']);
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
  const a = parseVersion(left);
  const b = parseVersion(right);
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
  let best = candidates[0];
  for (let i = 1; i < candidates.length; i += 1) {
    const cmp = compareVersions(candidates[i].tag_name, best.tag_name);
    if (cmp === 1) best = candidates[i];
  }
  return best;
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

function assetMatchesArch(name, arch) {
  const lower = String(name || '').toLowerCase();
  if (arch === 'arm64') return lower.includes('arm64') || lower.includes('aarch64');
  if (arch === 'x64') return lower.includes('x64') || lower.includes('x86_64') || lower.includes('amd64');
  return lower.includes(String(arch || '').toLowerCase());
}

function assetMatchesPlatform(name, platform) {
  const lower = String(name || '').toLowerCase();
  if (platform === 'darwin') return lower.includes('darwin') || lower.includes('mac') || lower.endsWith('.dmg');
  if (platform === 'win32') return lower.includes('win32') || lower.includes('win-') || lower.includes('windows') || lower.endsWith('.exe');
  return lower.includes('linux');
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
      && assetMatchesPlatform(item.name, platform)
      && assetMatchesArch(item.name, arch)
    ));
    if (match) {
      asset = match;
      break;
    }
  }
  if (!asset) {
    return { asset: null, sha256: null, manifestAsset };
  }

  let sha256 = null;
  if (manifest && Array.isArray(manifest.artifacts)) {
    const exact = manifest.artifacts.find((entry) => entry.basename === asset.name);
    if (exact) {
      sha256 = exact.sha256;
    } else {
      const ext = path.posix.extname(asset.name).toLowerCase();
      const sameExtAndSize = manifest.artifacts.filter((entry) => (
        path.posix.extname(entry.basename).toLowerCase() === ext
        && (entry.bytes === null || !Number.isFinite(asset.size) || entry.bytes === Number(asset.size))
      ));
      if (sameExtAndSize.length === 1) {
        sha256 = sameExtAndSize[0].sha256;
      }
    }
  }
  if (!sha256) {
    sha256 = extractDigestSha256(asset);
  }
  return { asset, sha256, manifestAsset };
}

function isAllowedDownloadUrl(rawUrl, options = {}) {
  try {
    const parsed = new URL(String(rawUrl));
    if (options.allowInsecureLoopbackForTests && parsed.protocol === 'http:') {
      return parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost';
    }
    if (parsed.protocol !== 'https:') return false;
    return ALLOWED_DOWNLOAD_HOSTS.includes(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

function sanitizeAssetFilename(name) {
  const base = path.basename(String(name || '')).trim();
  if (!base || base === '.' || base === '..' || base.includes('\0') || base !== String(name || '').trim()) {
    return null;
  }
  return base;
}

function requestWithRedirects(rawUrl, { signal, allowInsecureLoopbackForTests = false, redirectsLeft = MAX_REDIRECTS, accept = '*/*' }) {
  return new Promise((resolve, reject) => {
    if (!isAllowedDownloadUrl(rawUrl, { allowInsecureLoopbackForTests })) {
      reject(Object.assign(new Error(`disallowed update host: ${rawUrl}`), { code: 'disallowed-host' }));
      return;
    }
    const parsed = new URL(rawUrl);
    const transport = parsed.protocol === 'http:' ? http : https;
    const req = transport.get(
      parsed,
      {
        headers: {
          'user-agent': 'yanxu-story-desktop-updater',
          accept,
        },
      },
      (res) => {
        const code = res.statusCode || 0;
        if (code >= 300 && code < 400 && res.headers.location) {
          res.resume();
          if (redirectsLeft <= 0) {
            reject(Object.assign(new Error('too many redirects'), { code: 'too-many-redirects' }));
            return;
          }
          const nextUrl = new URL(res.headers.location, parsed).href;
          resolve(requestWithRedirects(nextUrl, {
            signal,
            allowInsecureLoopbackForTests,
            redirectsLeft: redirectsLeft - 1,
            accept,
          }));
          return;
        }
        resolve(res);
      },
    );
    req.setTimeout(REQUEST_TIMEOUT_MS, () => {
      req.destroy(Object.assign(new Error('update request timed out'), { code: 'timeout' }));
    });
    if (signal) {
      const onAbort = () => req.destroy(Object.assign(new Error('update aborted'), { code: 'aborted' }));
      if (signal.aborted) {
        onAbort();
        return;
      }
      signal.addEventListener('abort', onAbort, { once: true });
      req.on('close', () => signal.removeEventListener('abort', onAbort));
    }
    req.on('error', reject);
  });
}

async function readResponseText(res, maxBytes = 2 * 1024 * 1024) {
  const chunks = [];
  let total = 0;
  for await (const chunk of res) {
    total += chunk.length;
    if (total > maxBytes) {
      res.destroy();
      throw Object.assign(new Error('metadata response too large'), { code: 'response-too-large' });
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString('utf8');
}

function safeUnlink(filePath) {
  try {
    if (filePath && fs.existsSync(filePath)) fs.unlinkSync(filePath);
  } catch {
    /* best-effort cleanup */
  }
}

class DesktopUpdater {
  constructor(options = {}) {
    this.currentVersion = String(options.currentVersion || '0.0.0');
    this.platform = String(options.platform || process.platform);
    this.arch = String(options.arch || process.arch);
    this.downloadDir = options.downloadDir ? String(options.downloadDir) : '';
    this.releasesApiUrl = String(options.releasesApiUrl || DEFAULT_RELEASES_API_URL);
    this.allowInsecureLoopbackForTests = Boolean(options.allowInsecureLoopbackForTests);
    this.onChange = typeof options.onChange === 'function' ? options.onChange : () => {};
    this.openPath = typeof options.openPath === 'function' ? options.openPath : async () => 'unavailable';
    this.showItemInFolder = typeof options.showItemInFolder === 'function' ? options.showItemInFolder : () => {};
    this.stopEngine = typeof options.stopEngine === 'function' ? options.stopEngine : async () => {};
    this.startEngine = typeof options.startEngine === 'function' ? options.startEngine : async () => {};
    this.quitApp = typeof options.quitApp === 'function' ? options.quitApp : () => {};
    this.logger = typeof options.logger === 'function' ? options.logger : () => {};

    this._preferences = {
      autoCheck: options.autoCheck !== false,
      channel: VALID_CHANNELS.includes(options.channel) ? options.channel : 'auto',
    };
    this._activeAbort = null;
    this._matchedAsset = null;
    this._expectedSha256 = null;
    this._verifiedFilePath = null;
    this._state = {
      phase: 'idle',
      currentVersion: this.currentVersion,
      platform: this.platform,
      arch: this.arch,
      channel: this._preferences.channel,
      effectiveChannel: resolveEffectiveChannel(this._preferences.channel, this.currentVersion),
      autoCheck: this._preferences.autoCheck,
      latestVersion: null,
      releaseUrl: null,
      assetName: null,
      assetSize: null,
      hasChecksum: false,
      sha256: null,
      downloadedBytes: 0,
      totalBytes: 0,
      progress: 0,
      verified: false,
      errorCode: null,
      message: '',
      checkedAt: null,
    };
  }

  snapshot() {
    return { ...this._state };
  }

  _emit(patch) {
    Object.assign(this._state, patch);
    const snap = this.snapshot();
    try {
      this.onChange(snap);
    } catch {
      /* listener errors must not break updater state */
    }
    return snap;
  }

  setPreferences(patch = {}) {
    if (patch && typeof patch.autoCheck === 'boolean') {
      this._preferences.autoCheck = patch.autoCheck;
    }
    if (patch && VALID_CHANNELS.includes(patch.channel)) {
      this._preferences.channel = patch.channel;
    }
    return this._emit({
      autoCheck: this._preferences.autoCheck,
      channel: this._preferences.channel,
      effectiveChannel: resolveEffectiveChannel(this._preferences.channel, this.currentVersion),
    });
  }

  _setVerifiedDownloadForTest(filePath, assetName) {
    this._verifiedFilePath = filePath;
    this._emit({
      phase: 'downloaded',
      assetName,
      verified: true,
      progress: 1,
    });
  }

  async checkForUpdates(options = {}) {
    const requestedChannel = VALID_CHANNELS.includes(options.channel)
      ? options.channel
      : this._preferences.channel;
    const effectiveChannel = resolveEffectiveChannel(requestedChannel, this.currentVersion);
    const silent = Boolean(options.silent);

    if (this._state.phase === 'downloading') {
      return this.snapshot();
    }

    this._matchedAsset = null;
    this._expectedSha256 = null;
    this._verifiedFilePath = null;
    this._emit({
      phase: 'checking',
      channel: requestedChannel,
      effectiveChannel,
      errorCode: null,
      message: '',
      verified: false,
      downloadedBytes: 0,
      totalBytes: 0,
      progress: 0,
    });

    try {
      const res = await requestWithRedirects(this.releasesApiUrl, {
        allowInsecureLoopbackForTests: this.allowInsecureLoopbackForTests,
        accept: 'application/vnd.github+json',
      });
      if (res.statusCode === 404) {
        res.resume();
        return this._emit({
          phase: 'not-found',
          latestVersion: null,
          releaseUrl: null,
          assetName: null,
          assetSize: null,
          hasChecksum: false,
          checkedAt: Date.now(),
          message: effectiveChannel === 'prerelease'
            ? '未找到可公开查询的内测版本。'
            : '未找到可公开查询的正式版本。',
        });
      }
      if (res.statusCode === 403 || res.statusCode === 429) {
        res.resume();
        return this._emit({
          phase: 'error',
          errorCode: 'rate-limited',
          checkedAt: Date.now(),
          message: 'GitHub 暂时限制了查询，请稍后重试。',
        });
      }
      if ((res.statusCode || 0) < 200 || (res.statusCode || 0) >= 300) {
        res.resume();
        return this._emit({
          phase: 'error',
          errorCode: 'http-error',
          checkedAt: Date.now(),
          message: `发布信息暂时无法读取（HTTP ${res.statusCode || 'unknown'}）。`,
        });
      }
      const rawBody = await readResponseText(res);
      const parsed = JSON.parse(rawBody);
      const release = selectReleaseForChannel(parsed, effectiveChannel);
      if (!release) {
        return this._emit({
          phase: 'not-found',
          latestVersion: null,
          releaseUrl: null,
          assetName: null,
          assetSize: null,
          hasChecksum: false,
          checkedAt: Date.now(),
          message: effectiveChannel === 'prerelease'
            ? '暂无可用的内测预览版本。'
            : '暂无可用的正式发布版本。',
        });
      }

      const tag = release.tag_name.trim();
      const releaseUrl = `${PROJECT_RELEASES_URL}/tag/${encodeURIComponent(tag)}`;
      const cmp = compareVersions(this.currentVersion, tag);
      if (cmp === null) {
        return this._emit({
          phase: 'error',
          errorCode: 'uncomparable',
          latestVersion: tag,
          releaseUrl,
          checkedAt: Date.now(),
          message: `找到发布版本 ${tag}，暂时无法与当前版本比较。`,
        });
      }
      if (cmp >= 0) {
        return this._emit({
          phase: cmp === 0 ? 'current' : 'ahead',
          latestVersion: tag,
          releaseUrl,
          assetName: null,
          assetSize: null,
          hasChecksum: false,
          sha256: null,
          checkedAt: Date.now(),
          message: cmp === 0 ? '当前已是最新版本。' : `当前版本高于最新 ${effectiveChannel === 'prerelease' ? '预览版' : '正式版'} ${tag}。`,
        });
      }

      // Match platform/arch asset and fetch its manifest (if present) to obtain SHA-256.
      let manifest = null;
      const initialMatch = matchReleaseAsset(release.assets, {
        platform: this.platform,
        arch: this.arch,
        manifest: null,
      });
      if (initialMatch.manifestAsset && initialMatch.manifestAsset.browser_download_url) {
        try {
          const manifestRes = await requestWithRedirects(initialMatch.manifestAsset.browser_download_url, {
            allowInsecureLoopbackForTests: this.allowInsecureLoopbackForTests,
            accept: 'application/json',
          });
          if ((manifestRes.statusCode || 0) >= 200 && (manifestRes.statusCode || 0) < 300) {
            manifest = parseArtifactManifest(await readResponseText(manifestRes));
          } else {
            manifestRes.resume();
          }
        } catch (err) {
          this.logger('updater.manifest-fetch-failed', { code: err && err.code });
        }
      }

      const matched = matchReleaseAsset(release.assets, {
        platform: this.platform,
        arch: this.arch,
        manifest,
      });
      this._matchedAsset = matched.asset;
      this._expectedSha256 = matched.sha256;

      return this._emit({
        phase: 'available',
        latestVersion: tag,
        releaseUrl,
        assetName: matched.asset ? matched.asset.name : null,
        assetSize: matched.asset && Number.isFinite(matched.asset.size) ? Number(matched.asset.size) : null,
        hasChecksum: Boolean(matched.sha256),
        sha256: matched.sha256 || null,
        checkedAt: Date.now(),
        errorCode: null,
        message: matched.asset
          ? `发现新版本 ${tag}`
          : `发现新版本 ${tag}，但未找到匹配 ${this.platform}-${this.arch} 的安装包，可前往发布页下载。`,
      });
    } catch (error) {
      if (silent) {
        this.logger('updater.silent-check-failed', { code: error && error.code });
      }
      const code = error && error.code === 'timeout' ? 'timeout' : 'network-error';
      return this._emit({
        phase: 'error',
        errorCode: code,
        checkedAt: Date.now(),
        message: code === 'timeout' ? '检查更新超时，请稍后重试。' : '无法连接 GitHub，请检查网络后重试。',
      });
    }
  }

  async downloadUpdate() {
    if (this._state.phase === 'downloading') {
      return this.snapshot();
    }
    if (!this._matchedAsset || !this._matchedAsset.browser_download_url) {
      return this._emit({
        phase: 'error',
        errorCode: 'no-asset',
        message: '没有可下载的匹配安装包，请先检查更新或前往发布页下载。',
      });
    }
    if (!this._expectedSha256 || !SHA256_RE.test(this._expectedSha256)) {
      return this._emit({
        phase: 'error',
        errorCode: 'missing-checksum',
        message: '该版本缺少 SHA-256 校验值，已拒绝自动下载，请前往发布页手动核对下载。',
      });
    }
    const safeName = sanitizeAssetFilename(this._matchedAsset.name);
    if (!safeName || !this.downloadDir) {
      return this._emit({
        phase: 'error',
        errorCode: 'invalid-target',
        message: '安装包文件名或下载目录无效。',
      });
    }

    fs.mkdirSync(this.downloadDir, { recursive: true, mode: 0o700 });
    const targetPath = path.join(this.downloadDir, safeName);
    const partPath = `${targetPath}.part`;
    safeUnlink(partPath);
    safeUnlink(targetPath);

    const controller = new AbortController();
    this._activeAbort = controller;
    const expectedTotal = Number.isFinite(this._matchedAsset.size) ? Number(this._matchedAsset.size) : 0;

    this._emit({
      phase: 'downloading',
      errorCode: null,
      message: `正在下载 ${safeName}…`,
      downloadedBytes: 0,
      totalBytes: expectedTotal,
      progress: 0,
      verified: false,
    });

    let writeStream = null;
    try {
      const res = await requestWithRedirects(this._matchedAsset.browser_download_url, {
        signal: controller.signal,
        allowInsecureLoopbackForTests: this.allowInsecureLoopbackForTests,
      });
      if ((res.statusCode || 0) < 200 || (res.statusCode || 0) >= 300) {
        res.resume();
        throw Object.assign(new Error(`download failed with HTTP ${res.statusCode}`), { code: 'download-http-error' });
      }
      const headerLength = Number(res.headers['content-length'] || 0);
      const totalBytes = Number.isFinite(headerLength) && headerLength > 0 ? headerLength : expectedTotal;
      if (totalBytes > MAX_DOWNLOAD_BYTES) {
        res.destroy();
        throw Object.assign(new Error('installer exceeds size limit'), { code: 'too-large' });
      }

      const hash = crypto.createHash('sha256');
      writeStream = fs.createWriteStream(partPath, { mode: 0o600 });
      let downloadedBytes = 0;
      let lastEmit = 0;

      for await (const chunk of res) {
        downloadedBytes += chunk.length;
        if (downloadedBytes > MAX_DOWNLOAD_BYTES) {
          throw Object.assign(new Error('installer exceeds size limit'), { code: 'too-large' });
        }
        hash.update(chunk);
        if (!writeStream.write(chunk)) {
          await new Promise((resolve) => writeStream.once('drain', resolve));
        }
        const now = Date.now();
        if (now - lastEmit >= 120 || (totalBytes > 0 && downloadedBytes >= totalBytes)) {
          lastEmit = now;
          this._emit({
            downloadedBytes,
            totalBytes,
            progress: totalBytes > 0 ? Math.min(1, downloadedBytes / totalBytes) : 0,
          });
        }
      }
      await new Promise((resolve, reject) => {
        writeStream.end((err) => (err ? reject(err) : resolve()));
      });
      writeStream = null;

      const actualSha = hash.digest('hex').toLowerCase();
      if (actualSha !== this._expectedSha256.toLowerCase()) {
        safeUnlink(partPath);
        return this._emit({
          phase: 'error',
          errorCode: 'checksum-mismatch',
          downloadedBytes: 0,
          progress: 0,
          verified: false,
          message: '下载文件 SHA-256 校验未通过，已自动删除，请重试或前往发布页下载。',
        });
      }

      fs.renameSync(partPath, targetPath);
      this._cleanupStaleDownloads(safeName);
      this._verifiedFilePath = targetPath;
      return this._emit({
        phase: 'downloaded',
        downloadedBytes,
        totalBytes: totalBytes || downloadedBytes,
        progress: 1,
        verified: true,
        sha256: actualSha,
        errorCode: null,
        message: '下载完成并通过 SHA-256 校验。',
      });
    } catch (error) {
      if (writeStream) {
        writeStream.destroy();
      }
      safeUnlink(partPath);
      if (controller.signal.aborted || (error && error.code === 'aborted')) {
        return this._emit({
          phase: 'available',
          downloadedBytes: 0,
          progress: 0,
          verified: false,
          errorCode: null,
          message: '已取消下载。',
        });
      }
      const errorCode = (error && error.code) || 'download-failed';
      return this._emit({
        phase: 'error',
        errorCode,
        downloadedBytes: 0,
        progress: 0,
        verified: false,
        message: errorCode === 'disallowed-host'
          ? '下载跳转到了非信任域名，已拒绝。'
          : errorCode === 'timeout'
            ? '下载超时，请检查网络后重试。'
            : '下载安装包失败，请稍后重试或前往发布页手动下载。',
      });
    } finally {
      if (this._activeAbort === controller) this._activeAbort = null;
    }
  }

  _cleanupStaleDownloads(keepFileName) {
    if (!this.downloadDir) return;
    const installerSuffixes = ['.dmg', '.exe', '.zip', '.part'];
    try {
      for (const entry of fs.readdirSync(this.downloadDir)) {
        if (entry === keepFileName) continue;
        const lower = entry.toLowerCase();
        if (!installerSuffixes.some((ext) => lower.endsWith(ext))) continue;
        if (!lower.includes('yanxu') && !lower.endsWith('.part')) continue;
        safeUnlink(path.join(this.downloadDir, entry));
      }
    } catch {
      /* best-effort cleanup */
    }
  }

  cancelDownload() {
    if (this._activeAbort) {
      this._activeAbort.abort();
      return { kind: 'canceled' };
    }
    return { kind: 'idle' };
  }

  async openDownloadedUpdate() {
    const filePath = this._verifiedFilePath;
    if (!filePath || !this._state.verified || !fs.existsSync(filePath)) {
      return { kind: 'missing', message: '尚未下载并通过校验的安装包。' };
    }
    const ext = path.extname(filePath).toLowerCase();

    if (this.platform === 'win32' && ext === '.exe') {
      await this.stopEngine();
      const err = await this.openPath(filePath);
      if (err) {
        await this.startEngine();
        return {
          kind: 'failed',
          message: `无法启动安装程序：${err}。已尝试重启本地引擎，请稍后手动运行安装包。`,
        };
      }
      this.quitApp();
      return { kind: 'launched' };
    }

    if (this.platform === 'darwin' && ext === '.dmg') {
      const err = await this.openPath(filePath);
      if (err) {
        this.showItemInFolder(filePath);
        return { kind: 'revealed', message: '已定位安装包，请手动打开并拖入「应用程序」。' };
      }
      return { kind: 'opened' };
    }

    this.showItemInFolder(filePath);
    return { kind: 'revealed' };
  }
}

module.exports = {
  ALLOWED_DOWNLOAD_HOSTS,
  DEFAULT_RELEASES_API_URL,
  PROJECT_GITHUB_URL,
  PROJECT_RELEASES_URL,
  VALID_CHANNELS,
  DesktopUpdater,
  compareVersions,
  isAllowedDownloadUrl,
  matchReleaseAsset,
  parseArtifactManifest,
  resolveEffectiveChannel,
  selectReleaseForChannel,
};
