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
  assert.match(forgeConfig, /artifactName:\s*'YanxuStorySetup\.\$\{ext\}'/);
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

test('the sidecar travels as an extra resource, never inside app.asar', () => {
  assert.match(forgeConfig, /extraResource:\s*\[\s*path\.resolve\(__dirname,\s*'resources',\s*'sidecar'\)\s*\]/);
  assert.match(forgeConfig, /\^\\\/resources\(\$\|\\\/\)/);
  assert.match(forgeConfig, /asar:\s*true/);
});

test('packaging refuses a sidecar built for another CPU', () => {
  assert.match(forgeConfig, /readBinaryArch/);
  assert.match(forgeConfig, /architecture mismatch/);
  assert.match(forgeConfig, /packageAfterCopy/);
  assert.match(forgeConfig, /readBinaryPlatform/);
  assert.match(forgeConfig, /sidecar platform mismatch/);
});

test('the CI matrix really builds both macOS architectures and Windows x64', () => {
  assert.match(workflow, /push:\s*\n\s*branches:\s*\['codex\/alpha-build-\*'\]/);
  assert.match(workflow, /runner:\s*macos-14/);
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
  assert.match(workflow, /build-sidecar\.py --clean/);
  assert.match(workflow, /smoke-sidecar\.py/);
  assert.match(workflow, /verify-artifacts\.py --platform darwin --arch \$\{\{\s*matrix\.arch\s*\}\}/);
  assert.match(workflow, /verify-artifacts\.py --platform win32 --arch x64/);
  assert.match(workflow, /write-artifact-manifest\.py/);
  assert.match(workflow, /upload-artifact@v4/);
  assert.equal((workflow.match(/python scripts\/vendor_assets\.py/g) || []).length, 3);
  // A runner has no developer virtualenv; a `.venv/bin/python` here would only be
  // discovered on the release run.
  assert.equal(/\.venv\/bin\/python/.test(workflow), false);
});

test('CI artifacts are described as test builds, not public releases', () => {
  // The manifest is written by the script, so that is where "not signed" is
  // declared; the workflow must pass a matching note and never publish a release.
  assert.match(manifestScript, /"signed": bool\(args\.signed\)/);
  assert.match(manifestScript, /unsigned internal test build/);
  assert.match(workflow, /--note "[^"]*(internal test build|ad-hoc)/);
  assert.equal(/gh release create|action-gh-release/.test(workflow), false);
});

test('all native jobs exercise the packaged first-run renderer', () => {
  assert.equal((workflow.match(/node desktop\/scripts\/smoke-first-run\.js --app/g) || []).length, 3);
  assert.match(workflow, /xvfb-run -a node desktop\/scripts\/smoke-first-run/);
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
});
