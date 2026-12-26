'use strict';

/**
 * Where the desktop shell finds the sidecar and its read-only resources.
 *
 * Development runs the backend from the checkout with the project virtualenv;
 * a packaged build runs the frozen sidecar copied next to `app.asar`. Both
 * cases hand the backend absolute paths, so the process working directory never
 * decides which files a packaged app serves.
 */

const fs = require('node:fs');
const path = require('node:path');

const SIDECAR_DIRECTORY = 'sidecar';
const SIDECAR_BINARY = 'yanxu-sidecar';
const SIDECAR_CONTENTS_DIRECTORY = '_internal';
const LLAMA_DIRECTORY = 'llama';
const LLAMA_BINARY = 'llama-server';
const PLUGINS_DIRECTORY = 'plugins';
const LAUNCHER_RELATIVE = path.join('desktop', 'sidecar', 'main.py');

function developmentInterpreter(repoRoot, platform = process.platform) {
  // Windows virtualenvs keep executables in Scripts/, POSIX ones in bin/.
  return platform === 'win32'
    ? path.join(repoRoot, '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, '.venv', 'bin', 'python');
}

function llamaBinaryName(platform = process.platform) {
  return platform === 'win32' ? `${LLAMA_BINARY}.exe` : LLAMA_BINARY;
}

/**
 * @param {{isPackaged: boolean, resourcesPath?: string, repoRoot?: string,
 *          userDataPath: string, pythonInterpreter?: string, platform?: string}} options
 */
function desktopLayout(options) {
  const isPackaged = Boolean(options && options.isPackaged);
  const platform = (options && options.platform) || process.platform;
  const userDataPath = options && options.userDataPath;
  if (!userDataPath) throw new Error('desktopLayout requires userDataPath');

  if (isPackaged) {
    const resourcesPath = options.resourcesPath;
    if (!resourcesPath) throw new Error('packaged layout requires resourcesPath');
    const sidecarDir = path.join(resourcesPath, SIDECAR_DIRECTORY);
    const executable = path.join(
      sidecarDir,
      platform === 'win32' ? `${SIDECAR_BINARY}.exe` : SIDECAR_BINARY,
    );
    const resourceRoot = path.join(sidecarDir, SIDECAR_CONTENTS_DIRECTORY);
    const llamaServerPath = path.join(resourcesPath, LLAMA_DIRECTORY, llamaBinaryName(platform));
    return {
      mode: 'packaged',
      sidecar: { command: executable, args: [] },
      resourceRoot,
      configFile: path.join(resourceRoot, 'config.yaml'),
      pluginsDir: path.join(userDataPath, PLUGINS_DIRECTORY),
      llamaServerPath,
    };
  }

  const repoRoot = options.repoRoot;
  if (!repoRoot) throw new Error('development layout requires repoRoot');
  const interpreter = options.pythonInterpreter || developmentInterpreter(repoRoot, platform);
  const devLlamaCandidate = path.join(repoRoot, 'desktop', 'resources', LLAMA_DIRECTORY, llamaBinaryName(platform));
  const llamaServerPath = fs.existsSync(devLlamaCandidate) ? devLlamaCandidate : null;
  return {
    mode: 'development',
    sidecar: { command: interpreter, args: [path.join(repoRoot, LAUNCHER_RELATIVE)] },
    resourceRoot: repoRoot,
    configFile: path.join(repoRoot, 'config.yaml'),
    pluginsDir: path.join(userDataPath, PLUGINS_DIRECTORY),
    llamaServerPath,
  };
}

module.exports = {
  LAUNCHER_RELATIVE,
  LLAMA_BINARY,
  LLAMA_DIRECTORY,
  PLUGINS_DIRECTORY,
  SIDECAR_BINARY,
  SIDECAR_CONTENTS_DIRECTORY,
  SIDECAR_DIRECTORY,
  desktopLayout,
  developmentInterpreter,
  llamaBinaryName,
};
