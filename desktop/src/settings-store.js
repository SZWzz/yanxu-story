'use strict';

/**
 * Versioned desktop settings, stored under Electron's `userData` directory.
 *
 * Only the workspace location and desktop preferences belong here. Provider
 * credentials, project content and the story database stay in the vault, so a
 * settings file is safe to delete and never leaks a secret. Reading an unknown
 * version is not "guess anyway": it is reported as corrupt and quarantined, and
 * the author re-confirms the workspace. Silently falling back to a default path
 * is how an app starts writing into a directory nobody chose.
 */

const fs = require('node:fs');
const path = require('node:path');

const SETTINGS_VERSION = 1;
const SETTINGS_FILENAME = 'desktop-settings.json';

const PREFERENCE_KEYS = Object.freeze(['theme', 'autoCheckUpdates', 'updateChannel']);

function settingsPath(userDataDir) {
  return path.join(String(userDataDir), SETTINGS_FILENAME);
}

function isPlainObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function normalizePreferences(raw) {
  if (!isPlainObject(raw)) return {};
  const preferences = {};
  if (typeof raw.theme === 'string' && raw.theme.trim()) preferences.theme = raw.theme;
  if (typeof raw.autoCheckUpdates === 'boolean') preferences.autoCheckUpdates = raw.autoCheckUpdates;
  if (['auto', 'stable', 'prerelease'].includes(raw.updateChannel)) preferences.updateChannel = raw.updateChannel;
  return preferences;
}

/**
 * Parse a settings document.
 *
 * @returns {{ok: true, settings: {version: number, workspaceRoot: string|null, preferences: object}}
 *          | {ok: false, reason: 'corrupt'|'unsupported-version'|'invalid-workspace'}}
 */
function parseSettingsDocument(text) {
  let raw;
  try {
    raw = JSON.parse(String(text));
  } catch {
    return { ok: false, reason: 'corrupt' };
  }
  if (!isPlainObject(raw)) return { ok: false, reason: 'corrupt' };
  if (raw.version !== SETTINGS_VERSION) {
    // A file written by a newer build may mean something else entirely. Refuse
    // to reinterpret it as v1 and let the author choose again.
    return { ok: false, reason: raw.version === undefined ? 'corrupt' : 'unsupported-version' };
  }

  let workspaceRoot = null;
  if (raw.workspaceRoot !== undefined && raw.workspaceRoot !== null) {
    if (typeof raw.workspaceRoot !== 'string' || !raw.workspaceRoot.trim()) {
      return { ok: false, reason: 'invalid-workspace' };
    }
    const trimmed = raw.workspaceRoot.trim();
    if (!path.isAbsolute(trimmed)) return { ok: false, reason: 'invalid-workspace' };
    workspaceRoot = trimmed;
  }

  return {
    ok: true,
    settings: {
      version: SETTINGS_VERSION,
      workspaceRoot,
      preferences: normalizePreferences(raw.preferences),
    },
  };
}

function serializeSettings(settings) {
  const document = {
    version: SETTINGS_VERSION,
    workspaceRoot: settings && settings.workspaceRoot ? String(settings.workspaceRoot) : null,
    preferences: normalizePreferences(settings && settings.preferences),
  };
  return `${JSON.stringify(document, null, 2)}\n`;
}

class SettingsStore {
  constructor(options) {
    const filePath = options && options.filePath;
    if (!filePath) throw new Error('SettingsStore requires filePath');
    this.filePath = String(filePath);
    this._now = (options && options.now) || (() => Date.now());
  }

  /**
   * Read persisted settings. A corrupt file is preserved next to the original
   * (never overwritten in place) so a bad read cannot destroy evidence.
   *
   * @returns {{kind: 'ok', settings: object} | {kind: 'missing'}
   *          | {kind: 'corrupt', reason: string, quarantinedTo: string|null}}
   */
  load() {
    let text;
    try {
      text = fs.readFileSync(this.filePath, 'utf8');
    } catch (error) {
      if (error && error.code === 'ENOENT') return { kind: 'missing' };
      throw error;
    }

    const parsed = parseSettingsDocument(text);
    if (parsed.ok) return { kind: 'ok', settings: parsed.settings };
    return { kind: 'corrupt', reason: parsed.reason, quarantinedTo: this._quarantine() };
  }

  save(settings) {
    const directory = path.dirname(this.filePath);
    fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
    const temporary = `${this.filePath}.tmp-${process.pid}-${this._now()}`;
    fs.writeFileSync(temporary, serializeSettings(settings), { encoding: 'utf8', mode: 0o600 });
    fs.renameSync(temporary, this.filePath);
    return this.filePath;
  }

  _quarantine() {
    const stamp = new Date(this._now()).toISOString().replace(/[:.]/g, '-');
    const destination = `${this.filePath}.corrupt-${stamp}`;
    try {
      fs.renameSync(this.filePath, destination);
      return destination;
    } catch {
      return null;
    }
  }
}

module.exports = {
  SETTINGS_FILENAME,
  SETTINGS_VERSION,
  SettingsStore,
  parseSettingsDocument,
  serializeSettings,
  settingsPath,
};
