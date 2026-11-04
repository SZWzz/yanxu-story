'use strict';

/**
 * Electron Forge configuration.
 *
 * The packaged app contains the shell (`src/`, `ui/`) inside `app.asar` and the
 * frozen Python sidecar as an extra resource, copied verbatim next to it. The
 * sidecar is intentionally *not* unpacked into the asar: it is a directory tree
 * (`sidecar/_internal/...`) that the backend reads as ordinary files.
 *
 * Makers cover exactly the platforms the plan ships first: Squirrel.Windows on
 * Windows runners, DMG + ZIP on macOS runners, portable ZIP on Linux.
 * Auto-update remains outside this internal test build.
 */

const { execFileSync } = require('node:child_process');
const path = require('node:path');

const { expectedArchFor, readBinaryArch, readBinaryPlatform } = require('./src/binary-arch');
const { relocateResourceSymlinks } = require('./src/relocate-resources');

module.exports = {
  packagerConfig: {
    name: 'Yanxu Story',
    appBundleId: 'com.yanxustory.desktop',
    appCategoryType: 'public.app-category.productivity',
    icon: path.resolve(__dirname, 'assets', 'icon'),
    asar: true,
    // `desktop/resources/sidecar` is produced by `desktop/scripts/build-sidecar.py`.
    extraResource: [path.resolve(__dirname, 'resources', 'sidecar')],
    ignore: [
      /^\/out($|\/)/,
      /^\/build($|\/)/,
      /^\/test($|\/)/,
      /^\/resources($|\/)/,
      /^\/scripts($|\/)/,
      /^\/sidecar($|\/)/,
      /^\/requirements-sidecar\.txt$/,
      /^\/forge\.config\.js$/,
      /^\/package-lock\.json$/,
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
          execFileSync('codesign', ['--force', '--deep', '--sign', '-', bundle], {
            stdio: 'inherit',
          });
          execFileSync('codesign', ['--verify', '--deep', '--strict', bundle], { stdio: 'inherit' });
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
    },
  },
  rebuildConfig: {},
  makers: [
    {
      name: '@electron-forge/maker-squirrel',
      config: {
        name: 'yanxu_story',
        authors: 'Yanxu Story',
        description: 'Yanxu Story desktop workspace',
        setupExe: 'YanxuStorySetup.exe',
        setupIcon: path.resolve(__dirname, 'assets', 'icon.ico'),
      },
    },
    {
      name: '@electron-forge/maker-dmg',
      config: {
        name: 'Yanxu Story',
        format: 'ULFO',
        icon: path.resolve(__dirname, 'assets', 'icon.icns'),
      },
    },
    {
      name: '@electron-forge/maker-zip',
      platforms: ['darwin', 'win32', 'linux'],
    },
  ],
};
