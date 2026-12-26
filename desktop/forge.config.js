'use strict';

/**
 * Electron Forge configuration.
 *
 * The packaged app contains the shell (`src/`, `ui/`) inside `app.asar` and the
 * frozen Python sidecar as an extra resource, copied verbatim next to it. The
 * sidecar is intentionally *not* unpacked into the asar: it is a directory tree
 * (`sidecar/_internal/...`) that the backend reads as ordinary files.
 *
 * Makers cover exactly the platforms the plan ships first: an assisted NSIS
 * installer on Windows runners, DMG + ZIP on macOS runners, portable ZIP on
 * Linux. Auto-update remains outside this internal test build.
 *
 * Windows used to ship Squirrel.Windows. Squirrel is a *one-click* installer: it
 * copies the app into `%LOCALAPPDATA%` with no wizard, no directory choice and
 * no Control Panel entry, so the only thing an author could do with the build was
 * run the unpacked `Yanxu Story.exe` — which is exactly the "it just gives me an
 * exe" report. NSIS gives the expected Windows experience: install-mode page,
 * install-directory page, Start-menu/desktop shortcuts and an uninstall entry.
 */

const { execFileSync } = require('node:child_process');
const path = require('node:path');

const { expectedArchFor, readBinaryArch, readBinaryPlatform } = require('./src/binary-arch');
const {
  buildNotarizeOptions,
  buildOsxSignOptions,
  resolveMacSigningConfig,
} = require('./src/macos-signing');
const { relocateResourceSymlinks } = require('./src/relocate-resources');

const MAC_APP_ENTITLEMENTS = path.resolve(__dirname, 'signing', 'entitlements.mac.plist');
const MAC_SIDECAR_ENTITLEMENTS = path.resolve(__dirname, 'signing', 'entitlements.sidecar.plist');

module.exports = {
  packagerConfig: {
    name: 'Yanxu Story',
    appBundleId: 'com.yanxustory.desktop',
    appCategoryType: 'public.app-category.productivity',
    icon: path.resolve(__dirname, 'assets', 'icon'),
    win32metadata: {
      CompanyName: 'Yanxu Story',
      FileDescription: 'Yanxu Story — Local-first narrative writing workspace',
      OriginalFilename: 'Yanxu Story.exe',
      ProductName: 'Yanxu Story',
      InternalName: 'yanxu-story',
    },
    extendInfo: {
      CFBundleDisplayName: 'Yanxu Story',
      LSMinimumSystemVersion: '12.0',
      CFBundleLocalizations: ['zh_CN', 'en'],
      NSHumanReadableCopyright: 'Copyright © Yanxu Story contributors. Licensed under AGPL-3.0-or-later.',
    },
    asar: true,
    // `desktop/resources/sidecar` is produced by `desktop/scripts/build-sidecar.py`.
    // `desktop/resources/llama` is produced by `desktop/scripts/prepare-llama-server.py`.
    extraResource: [
      path.resolve(__dirname, 'resources', 'sidecar'),
      path.resolve(__dirname, 'resources', 'llama'),
    ],
    ignore: [
      /^\/out($|\/)/,
      /^\/build($|\/)/,
      /^\/test($|\/)/,
      /^\/resources($|\/)/,
      /^\/scripts($|\/)/,
      /^\/sidecar($|\/)/,
      /^\/signing($|\/)/,
      /^\/assets\/icon\.(icns|ico)$/,
      /^\/assets\/dmg-background(@2x)?\.png$/,
      /^\/requirements-sidecar\.txt$/,
      /^\/forge\.config\.js$/,
      /^\/package-lock\.json$/,
      /^\/README\.md$/,
      /\.DS_Store$/,
      /Thumbs\.db$/,
      /^\/node_modules($|\/)/,
    ],
  },
  hooks: {
    /**
     * Ad-hoc sign the macOS bundle.
     *
     * This is NOT a release signature: there is no Developer ID and no
     * notarization, so Gatekeeper still refuses a downloaded copy. What it fixes
     * is the bundle's own consistency — an unsigned packager output has
     * `Sealed Resources=none`, and macOS reports that as
     * "code has no resources but signature indicates they must be present",
     * which looks like a damaged download rather than an unidentified developer.
     * The frozen sidecar is signed ad-hoc by PyInstaller already, and `--deep`
     * keeps the nested frameworks consistent.
     */
    postPackage: async (_forgeConfig, options) => {
      const fs = require('node:fs');
      for (const outputPath of options.outputPaths || []) {
        if (options.platform !== 'darwin') {
          relocateResourceSymlinks(path.resolve(__dirname, 'resources', 'sidecar'), path.join(outputPath, 'resources', 'sidecar'));
          const llamaSource = path.resolve(__dirname, 'resources', 'llama');
          if (fs.existsSync(llamaSource)) {
            relocateResourceSymlinks(llamaSource, path.join(outputPath, 'resources', 'llama'));
          }
          continue;
        }
        // `outputPaths` is the per-platform output directory (it contains the
        // `.app`), not the bundle itself.
        const bundles = fs.existsSync(outputPath) && outputPath.endsWith('.app')
          ? [outputPath]
          : fs.readdirSync(outputPath)
            .filter((entry) => entry.endsWith('.app'))
            .map((entry) => path.join(outputPath, entry));
        if (bundles.length === 0) {
          throw new Error(`no .app bundle found under ${outputPath}`);
        }
        for (const bundle of bundles) {
          relocateResourceSymlinks(path.resolve(__dirname, 'resources', 'sidecar'), path.join(bundle, 'Contents', 'Resources', 'sidecar'));
          const llamaSource = path.resolve(__dirname, 'resources', 'llama');
          if (fs.existsSync(llamaSource)) {
            relocateResourceSymlinks(llamaSource, path.join(bundle, 'Contents', 'Resources', 'llama'));
          }
          const signing = resolveMacSigningConfig(process.env);
          if (signing.mode === 'developer-id') {
            const { signAsync } = await import('@electron/osx-sign');
            await signAsync(
              buildOsxSignOptions(bundle, signing, {
                appEntitlementsPath: MAC_APP_ENTITLEMENTS,
                sidecarEntitlementsPath: MAC_SIDECAR_ENTITLEMENTS,
              }),
            );
            execFileSync('codesign', ['--verify', '--strict', bundle], { stdio: 'inherit' });
            const notarizeOpts = buildNotarizeOptions(bundle, signing);
            if (notarizeOpts) {
              const { notarize } = await import('@electron/notarize');
              await notarize(notarizeOpts);
            }
          } else {
            execFileSync('codesign', ['--force', '--deep', '--sign', '-', bundle], {
              stdio: 'inherit',
            });
            execFileSync('codesign', ['--verify', '--deep', '--strict', bundle], { stdio: 'inherit' });
          }
        }
      }
    },
    /**
     * Refuse to package a sidecar built for another CPU. `resources/sidecar` is
     * a build artifact that survives between builds, so the alternative is an
     * installer that only fails on the author's machine.
     */
    packageAfterCopy: async (_config, _buildPath, _electronVersion, platform, arch) => {
      const executable = path.resolve(
        __dirname,
        'resources',
        'sidecar',
        platform === 'win32' ? 'yanxu-sidecar.exe' : 'yanxu-sidecar',
      );
      const actualPlatform = readBinaryPlatform(executable);
      if (actualPlatform !== platform) {
        throw new Error(`sidecar platform mismatch: ${executable} is ${actualPlatform}, packaging target is ${platform}`);
      }
      const actual = readBinaryArch(executable);
      const expected = expectedArchFor(arch);
      if (!expected) throw new Error(`unsupported target arch: ${arch}`);
      if (actual !== expected) {
        throw new Error(
          `sidecar architecture mismatch: ${executable} is ${actual}, packaging target is ${expected}. ` +
            'Rebuild it with desktop/scripts/build-sidecar.py using an interpreter of the target architecture.',
        );
      }

      const llamaExecutable = path.resolve(
        __dirname,
        'resources',
        'llama',
        platform === 'win32' ? 'llama-server.exe' : 'llama-server',
      );
      const fs = require('node:fs');
      if (!fs.existsSync(llamaExecutable)) {
        throw new Error(
          `bundled llama-server missing: ${llamaExecutable}. ` +
            `Run python desktop/scripts/prepare-llama-server.py --platform ${platform} --arch ${arch} --clean before packaging.`,
        );
      }
      const llamaPlatform = readBinaryPlatform(llamaExecutable);
      if (llamaPlatform !== platform) {
        throw new Error(
          `llama-server platform mismatch: ${llamaExecutable} is ${llamaPlatform}, packaging target is ${platform}`,
        );
      }
      const llamaArch = readBinaryArch(llamaExecutable);
      if (llamaArch !== expected) {
        throw new Error(
          `llama-server architecture mismatch: ${llamaExecutable} is ${llamaArch}, packaging target is ${expected}. ` +
            `Re-run python desktop/scripts/prepare-llama-server.py --platform ${platform} --arch ${arch} --clean.`,
        );
      }
    },
  },
  rebuildConfig: {},
  makers: [
    {
      // `electron-forge-maker-nsis` wraps electron-builder's NSIS target. It
      // builds on macOS/Linux too (electron-builder downloads its own
      // `makensis`), so the installer can be produced and inspected locally
      // instead of only on a Windows runner.
      name: 'electron-forge-maker-nsis',
      config: {
        // The maker nests this whole object under electron-builder's `nsis` key,
        // so `appId` cannot be set here. Pin the uninstall identity directly:
        // it is what Windows uses to recognise an upgrade of an existing install,
        // and deriving it from the package name would silently change it on a
        // rename. Value is UUIDv5("com.yanxustory.desktop") in electron-builder's
        // NSIS namespace, i.e. the same GUID `appId` would have produced.
        guid: '8D909E92-8965-5E89-841A-EAC9368A349E',
        artifactName: 'Yanxu-Story-${version}-win32-${arch}-Setup.${ext}',
        // Assisted installer: the author picks per-user/per-machine and the
        // install directory instead of being installed silently.
        oneClick: false,
        perMachine: false,
        allowElevation: true,
        allowToChangeInstallationDirectory: true,
        createDesktopShortcut: true,
        createStartMenuShortcut: true,
        shortcutName: 'Yanxu Story',
        uninstallDisplayName: 'Yanxu Story',
        // The workspace lives outside the install directory; an uninstall must
        // never delete the author's projects or `.storyide` state.
        deleteAppDataOnUninstall: false,
        runAfterFinish: true,
        installerIcon: path.resolve(__dirname, 'assets', 'icon.ico'),
        uninstallerIcon: path.resolve(__dirname, 'assets', 'icon.ico'),
        installerLanguages: ['zh_CN', 'en_US'],
        displayLanguageSelector: true,
      },
    },
    {
      name: '@electron-forge/maker-dmg',
      config: {
        name: 'Yanxu Story',
        format: 'ULFO',
        icon: path.resolve(__dirname, 'assets', 'icon.icns'),
        background: path.resolve(__dirname, 'assets', 'dmg-background.png'),
        iconSize: 88,
        contents: (opts) => [
          { x: 180, y: 185, type: 'file', path: opts.appPath },
          { x: 460, y: 185, type: 'link', path: '/Applications' },
        ],
        additionalDMGOptions: {
          window: {
            size: { width: 640, height: 400 },
          },
        },
      },
    },
    {
      name: '@electron-forge/maker-zip',
      platforms: ['darwin', 'win32', 'linux'],
    },
  ],
};
