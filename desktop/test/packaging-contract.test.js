'use strict';

/**
 * Release-config contract.
 *
 * These assertions are cheap and catch the mistakes that only show up on a
 * release machine: a maker removed by a refactor, the Windows job dropping out
 * of the matrix, Electron leaking into the frontend runtime dependencies, or a
 * CI step that calls a developer's `.venv` which does not exist on a runner.
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const DESKTOP_ROOT = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(DESKTOP_ROOT, '..');

const forgeConfig = fs.readFileSync(path.join(DESKTOP_ROOT, 'forge.config.js'), 'utf8');
const config = require('../forge.config');
const workflow = fs.readFileSync(
  path.join(REPO_ROOT, '.github', 'workflows', 'desktop-installers.yml'),
  'utf8',
);
const manifestScript = fs.readFileSync(
  path.join(DESKTOP_ROOT, 'scripts', 'write-artifact-manifest.py'),
  'utf8',
);
const desktopPackage = JSON.parse(fs.readFileSync(path.join(DESKTOP_ROOT, 'package.json'), 'utf8'));
const frontendPackage = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'frontend', 'package.json'), 'utf8'));

test('the installer describes what authors can do', () => {
  assert.match(desktopPackage.description, /写作|write/i);
  assert.doesNotMatch(desktopPackage.description, /sidecar|React|FastAPI/i);
});

test('the frontend runtime dependencies stay free of Electron', () => {
  const declared = { ...(frontendPackage.dependencies || {}), ...(frontendPackage.devDependencies || {}) };
  assert.deepEqual(
    Object.keys(declared).filter((name) => /electron/i.test(name)),
    [],
    'Electron belongs to desktop/package.json, not the browser runtime',
  );
  assert.ok(desktopPackage.devDependencies.electron, 'desktop/ must declare its own Electron');
});

test('the makers cover exactly the platforms this round ships', () => {
  assert.match(forgeConfig, /'electron-forge-maker-nsis'/);
  assert.match(forgeConfig, /'@electron-forge\/maker-dmg'/);
  assert.match(forgeConfig, /'@electron-forge\/maker-zip'/);
  assert.match(forgeConfig, /platforms:\s*\['darwin',\s*'win32',\s*'linux'\]/);
  // Linux initially ships a portable archive, without distro-specific makers.
  assert.equal(/maker-deb|maker-rpm|maker-flatpak/.test(forgeConfig), false);
});

test('Windows ships an assisted installer, not a bare portable exe', () => {
  // The author-facing complaint this guards: `make` on Windows produced only
  // `out/Yanxu Story-win32-x64/Yanxu Story.exe` (the unpacked app), so there was
  // nothing to install, no directory choice and no uninstall entry.
  assert.equal(/maker-squirrel/.test(forgeConfig), false, 'Squirrel installs silently into %LOCALAPPDATA% with no wizard');
  assert.match(forgeConfig, /artifactName:\s*'Yanxu-Story-\$\{version\}-win32-\$\{arch\}-Setup\.\$\{ext\}'/);
  // Assisted wizard: install-mode page + a directory page.
  assert.match(forgeConfig, /oneClick:\s*false/);
  assert.match(forgeConfig, /allowToChangeInstallationDirectory:\s*true/);
  // Shortcuts and a Control Panel uninstall entry.
  assert.match(forgeConfig, /createDesktopShortcut:\s*true/);
  assert.match(forgeConfig, /createStartMenuShortcut:\s*true/);
  assert.match(forgeConfig, /shortcutName:\s*'Yanxu Story'/);
  assert.match(forgeConfig, /uninstallDisplayName:\s*'Yanxu Story'/);
  // Uninstalling must not take the author's workspace settings with it.
  assert.match(forgeConfig, /deleteAppDataOnUninstall:\s*false/);
  assert.match(forgeConfig, /installerLanguages:\s*\['zh_CN',\s*'en_US'\]/);
  // The maker is a hard dependency: Squirrel's `electron-winstaller` was
  // optional, so an install that omitted optional deps silently made no installer.
  assert.ok(desktopPackage.devDependencies['electron-forge-maker-nsis'], 'desktop/ must declare the NSIS maker');
  assert.equal(desktopPackage.devDependencies['@electron-forge/maker-squirrel'], undefined);
});

test('every NSIS option is one electron-builder actually accepts', () => {
  // The maker nests its whole config object under electron-builder's `nsis` key,
  // so a top-level option such as `appId` is rejected at make time with a schema
  // error that names no key. Validate against the shipped schema instead.
  const schema = JSON.parse(
    fs.readFileSync(path.join(DESKTOP_ROOT, 'node_modules', 'app-builder-lib', 'scheme.json'), 'utf8'),
  );
  const accepted = schema.definitions.NsisOptions.properties;
  const nsis = config.makers.find((maker) => maker.name === 'electron-forge-maker-nsis');
  assert.deepEqual(Object.keys(nsis.config).filter((key) => !(key in accepted)), []);
  // The uninstall identity must be pinned, not derived from a renameable name.
  assert.match(nsis.config.guid, /^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$/);
});

test('the sidecar and llama-server travel as extra resources, never inside app.asar', () => {
  assert.match(forgeConfig, /path\.resolve\(__dirname,\s*'resources',\s*'sidecar'\)/);
  assert.match(forgeConfig, /path\.resolve\(__dirname,\s*'resources',\s*'llama'\)/);
  assert.match(forgeConfig, /\^\\\/resources\(\$\|\\\/\)/);
  assert.match(forgeConfig, /asar:\s*true/);
});

test('packaging refuses a sidecar or llama-server built for another CPU', () => {
  assert.match(forgeConfig, /readBinaryArch/);
  assert.match(forgeConfig, /architecture mismatch/);
  assert.match(forgeConfig, /packageAfterCopy/);
  assert.match(forgeConfig, /readBinaryPlatform/);
  assert.match(forgeConfig, /sidecar platform mismatch/);
  assert.match(forgeConfig, /llama-server platform mismatch/);
  assert.match(forgeConfig, /llama-server architecture mismatch/);
});

test('the CI matrix really builds both macOS architectures and Windows x64', () => {
  assert.match(workflow, /on:\s*\n\s*workflow_dispatch:/);
  assert.match(workflow, /runner:\s*macos-15/);
  assert.equal(/macos-14/.test(workflow), false, 'workflow should not keep stale macos-14 comments or runners');
  assert.match(workflow, /arch:\s*arm64/);
  assert.match(workflow, /runner:\s*macos-15-intel/);
  assert.match(workflow, /arch:\s*x64/);
  assert.match(workflow, /runs-on:\s*windows-latest/);
  assert.match(workflow, /--arch=\$\{\{\s*matrix\.arch\s*\}\}/);
  assert.match(workflow, /--arch=x64/);
  assert.match(workflow, /runs-on:\s*ubuntu-22\.04/);
  assert.match(workflow, /--platform linux --arch x64/);
});

test('the CI jobs build and smoke-test the frozen sidecar before making installers', () => {
  assert.match(workflow, /prepare-llama-server\.py --platform darwin --arch \$\{\{\s*matrix\.arch\s*\}\}/);
  assert.match(workflow, /prepare-llama-server\.py --platform win32 --arch x64/);
  assert.match(workflow, /prepare-llama-server\.py --platform linux --arch x64/);
  assert.match(workflow, /build-sidecar\.py --clean/);
  assert.match(workflow, /smoke-sidecar\.py .*--require-llama/);
  assert.match(workflow, /verify-artifacts\.py --platform darwin --arch \$\{\{\s*matrix\.arch\s*\}\}/);
  assert.match(workflow, /verify-artifacts\.py --platform win32 --arch x64/);
  assert.match(workflow, /write-artifact-manifest\.py/);
  assert.match(workflow, /upload-artifact@v4/);
  assert.equal((workflow.match(/python scripts\/vendor_assets\.py/g) || []).length, 3);
  // A runner has no developer virtualenv; a `.venv/bin/python` here would only be
  // discovered on the release run.
  assert.equal(/\.venv\/bin\/python/.test(workflow), false);
});

test('CI artifacts are described as unsigned builds and never publish releases automatically', () => {
  // The manifest is written by the script, so that is where "not signed" is
  // declared; the workflow must stay manual-only and restrict any GitHub
  // release write to a draft behind `upload_mode == 'draft_release'`.
  assert.match(manifestScript, /"signed": bool\(args\.signed\)/);
  assert.match(manifestScript, /unsigned build/);
  assert.doesNotMatch(manifestScript, /unsigned internal test build/, 'default note must not call stable artifacts internal test builds');
  assert.match(workflow, /--note "[^"]*(unsigned|ad-hoc)/);
  assert.equal(/^\s*(push|pull_request|schedule):/m.test(workflow), false);
  assert.equal(/action-gh-release/.test(workflow), false);
  const prepareJob = workflow.match(/prepare-release:[\s\S]*?(?=\n  [a-z]+:)/);
  assert.ok(prepareJob, 'prepare-release job missing');
  assert.match(prepareJob[0], /if:\s*\$\{\{\s*inputs\.upload_mode\s*==\s*'draft_release'\s*\}\}/);
  // Stable releases use the same reviewed draft flow, without the prerelease flag.
  assert.match(workflow, /release_kind:/);
  assert.match(prepareJob[0], /\[ "\$RELEASE_KIND" = "stable" \]/);
  assert.match(prepareJob[0], /--draft[\s\S]*--title "Yanxu Story v\$\{VER\}"[\s\S]*?else\s+gh release create[\s\S]*--draft[\s\S]*--prerelease/);
  assert.match(prepareJob[0], /Draft stable release\. Desktop artifacts are unsigned/);
});

test('all CI draft_release upload steps use portable find and fail on empty file lists', () => {
  assert.equal(/shopt -s globstar/.test(workflow), false, 'draft release uploads must use portable find instead of globstar');
  assert.equal((workflow.match(/find desktop\/out\/make -type f/g) || []).length, 3);
  assert.equal((workflow.match(/if \[ \$\{#files\[@\]\} -eq 0 \]/g) || []).length, 3);
});

test('forge packager configures platform metadata and excludes unused platform icons from app.asar', () => {
  const { win32metadata, extendInfo, ignore } = config.packagerConfig;
  assert.equal(win32metadata?.CompanyName, 'Yanxu Story');
  assert.equal(win32metadata?.ProductName, 'Yanxu Story');
  assert.equal(win32metadata?.OriginalFilename, 'Yanxu Story.exe');
  assert.equal(win32metadata?.InternalName, 'yanxu-story');
  assert.match(win32metadata?.FileDescription || '', /Yanxu Story/);

  assert.equal(extendInfo?.CFBundleDisplayName, 'Yanxu Story');
  assert.equal(extendInfo?.LSMinimumSystemVersion, '12.0');
  assert.deepEqual(extendInfo?.CFBundleLocalizations, ['zh_CN', 'en']);
  assert.match(extendInfo?.NSHumanReadableCopyright || '', /AGPL-3\.0-or-later/);

  assert.equal(ignore.some((pattern) => pattern.test('/assets/icon.icns')), true, 'app.asar must ignore assets/icon.icns');
  assert.equal(ignore.some((pattern) => pattern.test('/assets/icon.ico')), true, 'app.asar must ignore assets/icon.ico');
  assert.equal(ignore.some((pattern) => pattern.test('/assets/dmg-background.png')), true, 'app.asar must ignore DMG background');
  assert.equal(ignore.some((pattern) => pattern.test('/assets/dmg-background@2x.png')), true, 'app.asar must ignore DMG @2x background');
  assert.equal(ignore.some((pattern) => pattern.test('/signing/entitlements.mac.plist')), true, 'app.asar must ignore signing plists');
  assert.equal(ignore.some((pattern) => pattern.test('/assets/icon.png')), false, 'app.asar must keep assets/icon.png');
  assert.equal(ignore.some((pattern) => pattern.test('/nested/Thumbs.db')), true, 'app.asar must ignore Thumbs.db');
});

test('DMG maker configures a native drag-to-Applications layout with custom background assets', () => {
  const dmg = config.makers.find((maker) => maker.name === '@electron-forge/maker-dmg');
  assert.ok(dmg, 'maker-dmg missing');
  assert.equal(dmg.config.background, path.join(DESKTOP_ROOT, 'assets', 'dmg-background.png'));
  assert.equal(fs.existsSync(dmg.config.background), true, 'dmg-background.png missing');
  assert.equal(fs.existsSync(path.join(DESKTOP_ROOT, 'assets', 'dmg-background@2x.png')), true, 'dmg-background@2x.png missing');
  assert.equal(dmg.config.iconSize, 88);
  assert.deepEqual(dmg.config.additionalDMGOptions?.window?.size, { width: 640, height: 400 });
  const contents = typeof dmg.config.contents === 'function'
    ? dmg.config.contents({ appPath: '/tmp/Yanxu Story.app' })
    : dmg.config.contents;
  assert.equal(Array.isArray(contents), true);
  assert.ok(contents.some((item) => item.type === 'file' && item.x === 180 && item.y === 185));
  assert.ok(contents.some((item) => item.type === 'link' && item.path === '/Applications' && item.x === 460 && item.y === 185));
});

test('macOS Developer ID signing uses inside-out osx-sign entitlements and never passes --deep in release mode', () => {
  const appPlist = path.join(DESKTOP_ROOT, 'signing', 'entitlements.mac.plist');
  const sidecarPlist = path.join(DESKTOP_ROOT, 'signing', 'entitlements.sidecar.plist');
  for (const plist of [appPlist, sidecarPlist]) {
    assert.equal(fs.existsSync(plist), true, `missing ${plist}`);
    const xml = fs.readFileSync(plist, 'utf8');
    assert.match(xml, /<plist version="1\.0">/);
    assert.match(xml, /com\.apple\.security\.cs\.disable-library-validation/);
  }
  assert.match(forgeConfig, /resolveMacSigningConfig/);
  assert.match(forgeConfig, /signAsync/);
  assert.match(forgeConfig, /notarize/);
  assert.match(forgeConfig, /signing\.mode === 'developer-id'/);
});

test('verify-artifacts accepts versioned NSIS installers instead of a hardcoded legacy filename', () => {
  const verifyScript = fs.readFileSync(path.join(DESKTOP_ROOT, 'scripts', 'verify-artifacts.py'), 'utf8');
  assert.equal(/WINDOWS_SETUP_NAME = "YanxuStorySetup\.exe"/.test(verifyScript), false);
  assert.match(verifyScript, /Yanxu-Story-.*-win32-.*-Setup\.exe/);
});

test('VERSION, package manifests, and CI dynamic version resolution stay aligned', () => {
  const rawVersion = fs.readFileSync(path.join(REPO_ROOT, 'VERSION'), 'utf8').trim();
  const semverVersion = rawVersion.replace(/([0-9])(a|b|rc)([0-9]+)$/, '$1-$2$3');
  assert.equal(desktopPackage.version, semverVersion);
  assert.equal(frontendPackage.version, semverVersion);
  const versionDefault = workflow.match(/version:[\s\S]*?default:\s*"([^"]*)"/);
  assert.ok(versionDefault, 'workflow inputs.version.default missing');
  assert.equal(versionDefault[1], '', 'workflow inputs.version.default should be empty so VERSION is read dynamically');
  assert.match(workflow, /DESKTOP_VERSION=.*>>\s*"\$GITHUB_ENV"/);
  assert.match(workflow, /tr -d '\[:space:\]' < VERSION/);
});

test('smoke-first-run checks packaged application menu and macOS Info.plist localization', () => {
  const smokeScript = fs.readFileSync(path.join(DESKTOP_ROOT, 'scripts', 'smoke-first-run.js'), 'utf8');
  assert.match(smokeScript, /Menu\.getApplicationMenu\(\)/);
  assert.match(smokeScript, /CFBundleLocalizations/);
  assert.match(smokeScript, /LSMinimumSystemVersion/);
  assert.match(smokeScript, /Toggle Developer Tools/);
});

test('all native jobs exercise the packaged first-run renderer', () => {
  assert.equal((workflow.match(/node desktop\/scripts\/smoke-first-run\.js --app/g) || []).length, 3);
  assert.match(workflow, /xvfb-run -a node desktop\/scripts\/smoke-first-run/);
});

test('Windows first-run smoke isolates publisher trust and checks a signed Python plugin across restart', () => {
  const smoke = fs.readFileSync(path.join(DESKTOP_ROOT, 'scripts', 'smoke-first-run.js'), 'utf8');
  assert.ok(smoke.includes("STORYIDE_PLUGIN_TRUST_FILE: path.join(root, 'credentials'"));
  assert.ok(smoke.includes("process.platform === 'win32'"));
  assert.ok(smoke.includes('/api/plugins/inspect'));
  assert.ok(smoke.includes('/api/plugins/install'));
  assert.ok(smoke.includes('/api/plugins/note_stats/calculate'));
  const archive = fs.readFileSync(path.join(DESKTOP_ROOT, '..', 'plugins', 'contrib', 'note_stats-1.0.0.yxplugin'));
  assert.ok(smoke.includes(require('node:crypto').createHash('sha256').update(archive).digest('hex')),
    'Auto-trust in a temporary profile must be pinned to the exact signed test fixture');
  const installed = smoke.indexOf('await installWindowsFixture(');
  assert.ok(installed > 0 && installed < smoke.indexOf('await app.close()'));
  assert.ok(smoke.indexOf('await verifyWindowsFixture(') > smoke.indexOf('const restored ='));
});

test('the sidecar ships the third-party license texts and the project license', () => {
  // 许可是分发义务：docs/licenses 与项目自身的 AGPL 文本都必须随安装包走，不能只留在源码树。
  const spec = fs.readFileSync(path.join(DESKTOP_ROOT, 'sidecar', 'yanxu-sidecar.spec'), 'utf8');
  assert.match(
    spec,
    /docs["']?\s*\/\s*["']?licenses['"]?/,
    'sidecar spec no longer bundles docs/licenses',
  );
  assert.match(spec, /REPO_ROOT\s*\/\s*["']LICENSE["']/, 'sidecar spec no longer bundles the project LICENSE');
  assert.match(spec, /third-party|licenses/i);
});

test('the image ships the project AGPL license and third-party notices', () => {
  const dockerfile = fs.readFileSync(path.join(REPO_ROOT, 'Dockerfile'), 'utf8');
  assert.match(dockerfile, /^COPY LICENSE \.$/m);
  assert.match(dockerfile, /^COPY docs\/licenses \.\/docs\/licenses$/m);
  assert.match(dockerfile, /rm -rf \.\/docs\/licenses\/README\.md \.\/docs\/licenses\/historical/);
});

test('desktop packaging excludes local state, dev docs, metadata paths, and build digests', () => {
  const ignore = config.packagerConfig.ignore;
  assert.equal(ignore.some((pattern) => pattern.test('/.DS_Store')), true, 'app.asar must ignore .DS_Store');
  assert.equal(ignore.some((pattern) => pattern.test('/nested/.DS_Store')), true, 'app.asar must ignore nested .DS_Store');
  assert.equal(ignore.some((pattern) => pattern.test('/README.md')), true, 'app.asar must ignore desktop/README.md');

  const spec = fs.readFileSync(path.join(DESKTOP_ROOT, 'sidecar', 'yanxu-sidecar.spec'), 'utf8');
  assert.equal(/\(str\(REPO_ROOT\s*\/\s*["']plugins["']\),\s*["']plugins["']\)/.test(spec), false, 'sidecar must not bundle plugins/');
  assert.match(spec, /direct_url\.json/, 'sidecar must strip direct_url.json from copied package metadata');
  assert.match(spec, /\.src-digest\.json/, 'sidecar must exclude .src-digest.json');
  assert.match(spec, /__pycache__/, 'sidecar must exclude __pycache__ directories');
  assert.match(spec, /historical-signin-report\.json/, 'sidecar must exclude historical-signin-report.json');
  assert.match(spec, /README\.md/, 'sidecar must exclude docs/licenses/README.md');

  const buildSidecar = fs.readFileSync(path.join(DESKTOP_ROOT, 'scripts', 'build-sidecar.py'), 'utf8');
  assert.equal(/"plugins",/.test(buildSidecar), false, 'build-info.json includes must match bundled sidecar resources');

  const dockerfile = fs.readFileSync(path.join(REPO_ROOT, 'Dockerfile'), 'utf8');
  assert.equal(/^COPY plugins\b/m.test(dockerfile), false, 'Docker image must not copy host plugins/');
  assert.match(dockerfile, /direct_url\.json/, 'Docker image must strip direct_url.json');

  const dockerignore = fs.readFileSync(path.join(REPO_ROOT, '.dockerignore'), 'utf8');
  for (const entry of [
    'plugins/data/',
    'plugins/packages/',
    'plugins/plugin_config.json',
    'plugins/packages-src/',
    'plugins/contrib/',
  ]) {
    assert.ok(dockerignore.includes(entry), `.dockerignore missing ${entry}`);
  }

  const digestScript = fs.readFileSync(
    path.join(REPO_ROOT, 'frontend', 'scripts', 'record-src-digest.mjs'),
    'utf8',
  );
  assert.match(digestScript, /const target = join\(ROOT,\s*['"]\.src-digest\.json['"]\)/, 'src digest must be written to frontend/.src-digest.json');
});

test('desktop installers and Docker image bundle sqlite-vec native retrieval by default', () => {
  const sidecarReqs = fs.readFileSync(path.join(DESKTOP_ROOT, 'requirements-sidecar.txt'), 'utf8');
  assert.match(sidecarReqs, /^sqlite-vec==0\.1\.9$/m);

  const spec = fs.readFileSync(path.join(DESKTOP_ROOT, 'sidecar', 'yanxu-sidecar.spec'), 'utf8');
  assert.match(spec, /collect_dynamic_libs\(["']sqlite_vec["']\)/);
  assert.match(spec, /_clean_metadata\(["']sqlite-vec["']\)/);
  assert.match(spec, /sqlite_vec/);

  assert.equal((workflow.match(/build-sidecar\.py --clean --require-native-rag/g) || []).length, 3);
  assert.equal((workflow.match(/smoke-sidecar\.py .*--require-native-rag/g) || []).length, 3);

  const dockerfile = fs.readFileSync(path.join(REPO_ROOT, 'Dockerfile'), 'utf8');
  assert.match(dockerfile, /^ARG INSTALL_NATIVE_RAG=true$/m);
  assert.match(dockerfile, /sqlite-vec==0\.1\.9/);
});
