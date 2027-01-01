'use strict';

/**
 * Resolve (and optionally create) the one global workspace root.
 *
 * "Workspace root" is the vault: `<root>/.storyide` holds the story database and
 * every project lives under it. The desktop shell owns the choice; the backend
 * only ever receives the absolute path in `NOTES_DIR`. Nothing here moves,
 * merges or deletes existing data — switching locations is a pointer change,
 * and the plan is explicit that the old vault stays where it is.
 */

const fs = require('node:fs');
const { randomUUID } = require('node:crypto');
const os = require('node:os');
const path = require('node:path');

const DEFAULT_WORKSPACE_FOLDER = 'Yanxu Story';
const STATE_DIRECTORY = '.storyide';

function defaultWorkspaceRoot(homedir = os.homedir()) {
  return path.join(String(homedir), 'Documents', DEFAULT_WORKSPACE_FOLDER);
}

/**
 * Expand only the forms a folder dialog can hand back: `~`, `~/…`, `~\…`.
 * Everything else is taken literally so a stray `~user` cannot resolve into a
 * different person's home directory.
 */
function expandHome(candidate, homedir = os.homedir()) {
  const text = String(candidate == null ? '' : candidate).trim();
  if (text === '~') return String(homedir);
  if (text.startsWith('~/') || text.startsWith('~\\')) {
    return path.join(String(homedir), text.slice(2));
  }
  return text;
}

function hasExistingVault(root) {
  const marker = path.join(String(root), STATE_DIRECTORY);
  try {
    return fs.statSync(marker).isDirectory();
  } catch {
    return false;
  }
}

function isWritableDirectory(directory) {
  try {
    if (!fs.statSync(directory).isDirectory()) return false;
  } catch {
    return false;
  }
  try {
    fs.accessSync(directory, fs.constants.W_OK);
    if (process.platform === 'win32') {
      // W_OK alone cannot detect an ACL that denies file creation. Do not
      // truncate or reuse any existing file, even if a name collides.
      const probe = path.join(directory, '.yanxu-write-' + randomUUID() + '.tmp');
      const handle = fs.openSync(probe, 'wx', 0o600);
      try {
        fs.closeSync(handle);
      } finally {
        fs.unlinkSync(probe);
      }
    }
    return true;
  } catch {
    return false;
  }
}

/**
 * Validate a candidate workspace and create it when missing.
 *
 * @returns {{kind: 'ok', root: string, hadExistingVault: boolean, created: boolean}
 *          | {kind: 'invalid', reason: string, detail: string}}
 */
function inspectWorkspace(candidate, options = {}) {
  const homedir = options.homedir || os.homedir();
  const expanded = expandHome(candidate, homedir);
  if (!expanded) {
    return { kind: 'invalid', reason: 'empty', detail: '没有选择任何文件夹。' };
  }
  if (!path.isAbsolute(expanded)) {
    return {
      kind: 'invalid',
      reason: 'relative',
      detail: `无法定位「${expanded}」。请重新选择文件夹，或填写完整的绝对路径。`,
    };
  }

  const root = path.resolve(expanded);
  let stat = null;
  try {
    stat = fs.statSync(root);
  } catch (error) {
    if (!error || error.code !== 'ENOENT') {
      return { kind: 'invalid', reason: 'unreadable', detail: `无法读取「${root}」，请检查访问权限或选择其他文件夹。` };
    }
  }

  if (stat && !stat.isDirectory()) {
    return { kind: 'invalid', reason: 'not-a-directory', detail: `「${root}」是文件。请选择一个文件夹。` };
  }

  let created = false;
  if (!stat) {
    try {
      fs.mkdirSync(root, { recursive: true });
      created = true;
    } catch (error) {
      return {
        kind: 'invalid',
        reason: 'cannot-create',
        detail: `无法创建「${root}」。请检查写入权限或更换位置。`,
      };
    }
  }

  // Canonicalize after creation: on macOS `/var/...` is a symlink to
  // `/private/var/...`, and the backend resolves the path before reporting it.
  // Storing the canonical root means the settings file, the API and the UI all
  // name the same directory instead of two spellings of it.
  let canonical = root;
  try {
    canonical = fs.realpathSync(root);
  } catch {
    /* keep the resolved path; writability was already checked */
  }

  if (!isWritableDirectory(canonical)) {
    return { kind: 'invalid', reason: 'not-writable', detail: `无法在「${root}」中保存作品，请换一个文件夹。` };
  }

  const marker = path.join(canonical, STATE_DIRECTORY);
  let markerStat = null;
  try {
    markerStat = fs.statSync(marker);
  } catch (error) {
    if (!error || error.code !== 'ENOENT') {
      return {
        kind: 'invalid',
        reason: 'vault-unreadable',
        detail: `无法读取「${marker}」中的写作记录，请检查访问权限。`,
      };
    }
  }
  if (markerStat && !markerStat.isDirectory()) {
    return {
      kind: 'invalid',
      reason: 'vault-not-directory',
      detail: `「${marker}」与工作区所需的文件夹重名。请换一个位置，保留原文件。`,
    };
  }
  if (markerStat && !isWritableDirectory(marker)) {
    return {
      kind: 'invalid',
      reason: 'not-writable',
      detail: `无法在「${marker}」中保存写作记录，请检查写入权限或更换工作区。`,
    };
  }

  return {
    kind: 'ok',
    root: canonical,
    hadExistingVault: Boolean(markerStat && markerStat.isDirectory()),
    created,
  };
}

module.exports = {
  DEFAULT_WORKSPACE_FOLDER,
  STATE_DIRECTORY,
  defaultWorkspaceRoot,
  expandHome,
  hasExistingVault,
  inspectWorkspace,
  isWritableDirectory,
};
