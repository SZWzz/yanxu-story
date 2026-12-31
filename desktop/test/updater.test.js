'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');

const {
  DesktopUpdater,
  compareVersions,
  isAllowedDownloadUrl,
  matchReleaseAsset,
  parseArtifactManifest,
  resolveEffectiveChannel,
  selectReleaseForChannel,
} = require('../src/updater');

function sha256Hex(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function makeTempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-updater-'));
}

test('compareVersions handles SemVer and PEP 440 prerelease ordering', () => {
  assert.equal(compareVersions('0.6.4a1', '0.6.4-a1'), 0);
  assert.equal(compareVersions('0.6.4a1', '0.6.4a2'), -1);
  assert.equal(compareVersions('0.6.4-a1', '0.6.4'), -1);
  assert.equal(compareVersions('0.6.4', '0.6.10'), -1);
  assert.equal(compareVersions('0.6.4', 'v0.6.4'), 0);
  assert.equal(compareVersions('0.7.0', '0.6.4a1'), 1);
  assert.equal(compareVersions('nightly', '0.6.4'), null);
});

test('resolveEffectiveChannel follows explicit choice or current prerelease status', () => {
  assert.equal(resolveEffectiveChannel('auto', '0.6.4a1'), 'prerelease');
  assert.equal(resolveEffectiveChannel('auto', '0.6.4-a1'), 'prerelease');
  assert.equal(resolveEffectiveChannel('auto', '0.6.4'), 'stable');
  assert.equal(resolveEffectiveChannel('stable', '0.6.4a1'), 'stable');
  assert.equal(resolveEffectiveChannel('prerelease', '0.6.4'), 'prerelease');
});

test('selectReleaseForChannel picks highest non-draft release matching channel', () => {
  const releases = [
    { tag_name: 'internal-0.6.5a1', draft: true, prerelease: true, assets: [] },
    { tag_name: 'v0.6.4a2', draft: false, prerelease: true, assets: [] },
    { tag_name: 'v0.6.3', draft: false, prerelease: false, assets: [] },
    { tag_name: 'v0.6.4a10', draft: false, prerelease: true, assets: [] },
    { tag_name: 'v0.6.2', draft: false, prerelease: false, assets: [] },
  ];
  assert.equal(selectReleaseForChannel(releases, 'stable')?.tag_name, 'v0.6.3');
  assert.equal(selectReleaseForChannel(releases, 'prerelease')?.tag_name, 'v0.6.4a10');
});

test('a non-version tag cannot hide comparable versions in the same channel', () => {
  const nightly = { tag_name: 'nightly', draft: false, prerelease: true };
  const release = { tag_name: 'v0.6.4a10', draft: false, prerelease: true };
  assert.equal(selectReleaseForChannel([nightly, release], 'prerelease'), release);
  // Preserve the explicit "uncomparable" state when no parseable tag exists.
  assert.equal(selectReleaseForChannel([nightly], 'prerelease'), nightly);
});

test('the Windows ZIP fallback cannot select darwin or a partial architecture name', () => {
  const darwin = { name: 'Yanxu-Story-darwin-x64-0.6.5.zip' };
  const wrongArch = { name: 'Yanxu-Story-win32-x640-0.6.5.zip' };
  const windows = { name: 'Yanxu-Story-win32-x64-0.6.5.zip' };
  const target = { platform: 'win32', arch: 'x64', manifest: null };
  assert.equal(matchReleaseAsset([darwin], target).asset, null);
  assert.equal(matchReleaseAsset([wrongArch], target).asset, null);
  assert.equal(matchReleaseAsset([darwin, windows], target).asset, windows);
  for (const name of ['story-win-amd64.zip', 'story-windows-x86_64.zip']) {
    assert.equal(matchReleaseAsset([{ name }], target).asset.name, name);
  }
});

test('a foreign manifest cannot supply a checksum through the size fallback', () => {
  const windows = { name: 'Yanxu-Story-win32-x64-0.6.5.zip', size: 128 };
  for (const [platform, arch] of [['darwin', 'x64'], ['win32', 'arm64']]) {
    const manifest = parseArtifactManifest(JSON.stringify({
      platform, arch, artifacts: [{ file: 'foreign.zip', bytes: 128, sha256: 'a'.repeat(64) }],
    }));
    const target = { platform: 'win32', arch: 'x64', manifest };
    assert.equal(matchReleaseAsset([windows], target).sha256, null);
    const digest = 'b'.repeat(64);
    const direct = { ...windows, digest: 'sha256:' + digest };
    assert.equal(matchReleaseAsset([direct], target).sha256, digest);
  }
});

test('matchReleaseAsset matches platform, arch, and SHA-256 from manifest or digest', () => {
  const dmgBytes = 1024;
  const dmgSha = 'a'.repeat(64);
  const exeSha = 'b'.repeat(64);
  const assets = [
    {
      name: 'Yanxu-Story-0.6.5-darwin-x64.dmg',
      size: dmgBytes,
      browser_download_url: 'https://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/Yanxu-Story-0.6.5-darwin-x64.dmg',
    },
    {
      name: 'Yanxu-Story-0.6.5-darwin-arm64.dmg',
      size: dmgBytes,
      browser_download_url: 'https://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/Yanxu-Story-0.6.5-darwin-arm64.dmg',
    },
    {
      name: 'artifact-manifest-darwin-arm64.json',
      size: 200,
      browser_download_url: 'https://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/artifact-manifest-darwin-arm64.json',
    },
    {
      name: 'Yanxu-Story-0.6.5-win32-x64-Setup.exe',
      size: 2048,
      digest: `sha256:${exeSha}`,
      browser_download_url: 'https://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/Yanxu-Story-0.6.5-win32-x64-Setup.exe',
    },
  ];
  const manifest = parseArtifactManifest(JSON.stringify({
    platform: 'darwin',
    arch: 'arm64',
    artifacts: [
      { file: 'desktop/out/make/Yanxu Story.dmg', bytes: dmgBytes, sha256: dmgSha },
    ],
  }));

  const mac = matchReleaseAsset(assets, { platform: 'darwin', arch: 'arm64', manifest });
  assert.equal(mac.asset.name, 'Yanxu-Story-0.6.5-darwin-arm64.dmg');
  assert.equal(mac.sha256, dmgSha);
  assert.equal(mac.manifestAsset.name, 'artifact-manifest-darwin-arm64.json');

  const win = matchReleaseAsset(assets, { platform: 'win32', arch: 'x64', manifest: null });
  assert.equal(win.asset.name, 'Yanxu-Story-0.6.5-win32-x64-Setup.exe');
  assert.equal(win.sha256, exeSha);

  // Refuses wrong arch
  const missingLinux = matchReleaseAsset(assets, { platform: 'linux', arch: 'x64', manifest: null });
  assert.equal(missingLinux.asset, null);
});

test('isAllowedDownloadUrl permits only HTTPS GitHub release hosts', () => {
  assert.equal(isAllowedDownloadUrl('https://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/app.dmg'), true);
  assert.equal(isAllowedDownloadUrl('https://objects.githubusercontent.com/some/blob'), true);
  assert.equal(isAllowedDownloadUrl('https://api.github.com/repos/SZWzz/yanxu-story/releases'), true);
  assert.equal(isAllowedDownloadUrl('http://github.com/SZWzz/yanxu-story/releases/download/v0.6.5/app.dmg'), false);
  assert.equal(isAllowedDownloadUrl('https://evil.example/app.dmg'), false);
});

test('DesktopUpdater downloads, verifies SHA-256, rejects tampering, and runs platform open/install flow', async (t) => {
  const payload = Buffer.from('yanxu-installer-test-payload');
  const goodSha = sha256Hex(payload);
  let serveCorrupted = false;

  const server = http.createServer((req, res) => {
    if (req.url === '/releases') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify([
        {
          tag_name: 'v0.6.5a1',
          draft: false,
          prerelease: true,
          html_url: 'https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.5a1',
          assets: [
            {
              name: 'Yanxu-Story-0.6.5-a1-win32-x64-Setup.exe',
              size: payload.length,
              browser_download_url: `http://127.0.0.1:${server.address().port}/download/setup.exe`,
            },
            {
              name: 'artifact-manifest-win32-x64.json',
              size: 120,
              browser_download_url: `http://127.0.0.1:${server.address().port}/download/manifest.json`,
            },
          ],
        },
      ]));
      return;
    }
    if (req.url === '/download/manifest.json') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({
        platform: 'win32',
        arch: 'x64',
        artifacts: [{ file: 'desktop/out/make/Yanxu-Story-0.6.5-a1-win32-x64-Setup.exe', bytes: payload.length, sha256: goodSha }],
      }));
      return;
    }
    if (req.url === '/download/setup.exe') {
      res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-length': String(payload.length) });
      res.end(serveCorrupted ? Buffer.from('yanxu-installer-TAMPERED-pay') : payload);
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));

  const base = `http://127.0.0.1:${server.address().port}`;
  const downloadDir = makeTempDir();
  t.after(() => fs.rmSync(downloadDir, { recursive: true, force: true }));

  const events = [];
  const calls = [];
  const updater = new DesktopUpdater({
    currentVersion: '0.6.4a1',
    platform: 'win32',
    arch: 'x64',
    downloadDir,
    releasesApiUrl: `${base}/releases`,
    allowInsecureLoopbackForTests: true,
    onChange: (state) => events.push(state.phase),
    openPath: async (filePath) => { calls.push(['openPath', filePath]); return ''; },
    showItemInFolder: (filePath) => { calls.push(['reveal', filePath]); },
    stopEngine: async () => { calls.push(['stopEngine']); },
    quitApp: () => { calls.push(['quitApp']); },
  });

  const checked = await updater.checkForUpdates();
  assert.equal(checked.phase, 'available');
  assert.equal(checked.effectiveChannel, 'prerelease');
  assert.equal(checked.latestVersion, 'v0.6.5a1');
  assert.equal(checked.assetName, 'Yanxu-Story-0.6.5-a1-win32-x64-Setup.exe');

  // Tampered bytes must fail SHA-256 verification and delete the file.
  serveCorrupted = true;
  const tampered = await updater.downloadUpdate();
  assert.equal(tampered.phase, 'error');
  assert.equal(tampered.errorCode, 'checksum-mismatch');
  assert.deepEqual(fs.readdirSync(downloadDir), []);

  // Re-check and download valid bytes.
  serveCorrupted = false;
  await updater.checkForUpdates();
  const downloaded = await updater.downloadUpdate();
  assert.equal(downloaded.phase, 'downloaded');
  assert.equal(downloaded.verified, true);
  assert.equal(downloaded.sha256, goodSha);
  assert.ok(fs.existsSync(path.join(downloadDir, 'Yanxu-Story-0.6.5-a1-win32-x64-Setup.exe')));

  // Windows installer flow must stop engine BEFORE launching installer, then quit.
  const opened = await updater.openDownloadedUpdate();
  assert.equal(opened.kind, 'launched');
  assert.deepEqual(calls.map((entry) => entry[0]), ['stopEngine', 'openPath', 'quitApp']);
  assert.ok(events.includes('checking') && events.includes('downloading') && events.includes('downloaded'));
});

test('DesktopUpdater refuses download when release has no SHA-256 checksum', async (t) => {
  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify([
      {
        tag_name: 'v0.6.5',
        draft: false,
        prerelease: false,
        assets: [
          {
            name: 'Yanxu-Story-0.6.5-darwin-arm64.dmg',
            size: 123,
            browser_download_url: `http://127.0.0.1:${server.address().port}/app.dmg`,
          },
        ],
      },
    ]));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));

  const downloadDir = makeTempDir();
  t.after(() => fs.rmSync(downloadDir, { recursive: true, force: true }));

  const updater = new DesktopUpdater({
    currentVersion: '0.6.4',
    platform: 'darwin',
    arch: 'arm64',
    downloadDir,
    releasesApiUrl: `http://127.0.0.1:${server.address().port}/releases`,
    allowInsecureLoopbackForTests: true,
  });
  const checked = await updater.checkForUpdates();
  assert.equal(checked.phase, 'available');
  assert.equal(checked.hasChecksum, false);
  const res = await updater.downloadUpdate();
  assert.equal(res.phase, 'error');
  assert.equal(res.errorCode, 'missing-checksum');
});

test('DesktopUpdater macOS openDownloadedUpdate opens the DMG without calling stopEngine or quitApp', async () => {
  const downloadDir = makeTempDir();
  try {
    const filePath = path.join(downloadDir, 'Yanxu-Story-0.6.5-darwin-arm64.dmg');
    fs.writeFileSync(filePath, 'dmg');
    const calls = [];
    const updater = new DesktopUpdater({
      currentVersion: '0.6.4',
      platform: 'darwin',
      arch: 'arm64',
      downloadDir,
      openPath: async (target) => { calls.push(['openPath', target]); return ''; },
      stopEngine: async () => { calls.push(['stopEngine']); },
      quitApp: () => { calls.push(['quitApp']); },
    });
    updater._setVerifiedDownloadForTest(filePath, 'Yanxu-Story-0.6.5-darwin-arm64.dmg');
    const res = await updater.openDownloadedUpdate();
    assert.equal(res.kind, 'opened');
    assert.deepEqual(calls, [['openPath', filePath]]);
  } finally {
    fs.rmSync(downloadDir, { recursive: true, force: true });
  }
});

test('DesktopUpdater linux openDownloadedUpdate reveals the archive in folder', async () => {
  const downloadDir = makeTempDir();
  try {
    const filePath = path.join(downloadDir, 'Yanxu-Story-0.6.5-linux-x64.zip');
    fs.writeFileSync(filePath, 'zip');
    const calls = [];
    const updater = new DesktopUpdater({
      currentVersion: '0.6.4',
      platform: 'linux',
      arch: 'x64',
      downloadDir,
      showItemInFolder: (target) => { calls.push(['reveal', target]); },
      openPath: async () => { calls.push(['openPath']); return ''; },
    });
    updater._setVerifiedDownloadForTest(filePath, 'Yanxu-Story-0.6.5-linux-x64.zip');
    const res = await updater.openDownloadedUpdate();
    assert.equal(res.kind, 'revealed');
    assert.deepEqual(calls, [['reveal', filePath]]);
  } finally {
    fs.rmSync(downloadDir, { recursive: true, force: true });
  }
});

test('DesktopUpdater removes stale downloaded installers while preserving the newly verified file', async (t) => {
  const payload = Buffer.from('new-release-bytes');
  const goodSha = sha256Hex(payload);
  const server = http.createServer((req, res) => {
    if (req.url === '/releases') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify([
        {
          tag_name: 'v0.6.5',
          draft: false,
          prerelease: false,
          assets: [
            {
              name: 'Yanxu-Story-0.6.5-darwin-arm64.dmg',
              size: payload.length,
              digest: `sha256:${goodSha}`,
              browser_download_url: `http://127.0.0.1:${server.address().port}/new.dmg`,
            },
          ],
        },
      ]));
      return;
    }
    if (req.url === '/new.dmg') {
      res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-length': String(payload.length) });
      res.end(payload);
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));

  const downloadDir = makeTempDir();
  t.after(() => fs.rmSync(downloadDir, { recursive: true, force: true }));
  fs.writeFileSync(path.join(downloadDir, 'Yanxu-Story-0.6.3-darwin-arm64.dmg'), 'old');
  fs.writeFileSync(path.join(downloadDir, 'Yanxu-Story-0.6.4-darwin-arm64.dmg.part'), 'stale-part');
  fs.writeFileSync(path.join(downloadDir, 'notes.txt'), 'keep-unrelated');

  const updater = new DesktopUpdater({
    currentVersion: '0.6.4',
    platform: 'darwin',
    arch: 'arm64',
    downloadDir,
    releasesApiUrl: `http://127.0.0.1:${server.address().port}/releases`,
    allowInsecureLoopbackForTests: true,
  });
  await updater.checkForUpdates();
  const downloaded = await updater.downloadUpdate();
  assert.equal(downloaded.phase, 'downloaded');
  assert.deepEqual(fs.readdirSync(downloadDir).sort(), [
    'Yanxu-Story-0.6.5-darwin-arm64.dmg',
    'notes.txt',
  ]);
});

test('Windows installer openPath failure restarts the engine and avoids quitting', async (t) => {
  const downloadDir = makeTempDir();
  t.after(() => fs.rmSync(downloadDir, { recursive: true, force: true }));
  const installerPath = path.join(downloadDir, 'Yanxu-Story-0.6.5-win32-x64-Setup.exe');
  fs.writeFileSync(installerPath, 'fake-installer');

  const events = [];
  const updater = new DesktopUpdater({
    currentVersion: '0.6.4',
    platform: 'win32',
    arch: 'x64',
    downloadDir,
    stopEngine: async () => { events.push('stop'); },
    startEngine: async () => { events.push('start'); },
    openPath: async () => 'Access denied',
    quitApp: () => { events.push('quit'); },
  });
  updater._verifiedFilePath = installerPath;
  updater._state.verified = true;

  const res = await updater.openDownloadedUpdate();
  assert.equal(res.kind, 'failed');
  assert.match(res.message, /Access denied/);
  assert.match(res.message, /重启本地服务/);
  assert.deepEqual(events, ['stop', 'start']);
});
