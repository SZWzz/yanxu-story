'use strict';

/**
 * Decide what the shell does on launch, without touching Electron.
 *
 * The rule that matters: without a confirmed workspace there is **no start**.
 * A missing settings file, a quarantined one, or an unusable recorded path all
 * land on the first-run page; none of them silently falls back to `./data` or to
 * the default `~/Documents` folder before the author says so.
 */

function planBoot(options) {
  const settings = options && options.settings;
  const smokeWorkspace = options && options.smokeWorkspace;

  if (smokeWorkspace) {
    return { kind: 'start', workspaceRoot: smokeWorkspace, reason: 'smoke' };
  }
  if (!settings || typeof settings !== 'object') {
    return { kind: 'first-run', reason: 'no-settings' };
  }
  const root = typeof settings.workspaceRoot === 'string' ? settings.workspaceRoot.trim() : '';
  if (!root) {
    return { kind: 'first-run', reason: 'no-workspace' };
  }
  return { kind: 'start', workspaceRoot: root, reason: 'saved-workspace' };
}

/**
 * `switchWorkspace` asks for confirmation only when the location actually
 * changes, and never when there was no previous workspace.
 */
function needsSwitchConfirmation(previous, next) {
  if (!previous || !next) return false;
  return previous !== next;
}

module.exports = { needsSwitchConfirmation, planBoot };
