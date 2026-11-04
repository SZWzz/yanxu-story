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
      detail: `工作区必须是绝对路径，收到的是「${expanded}」。`,
    };
  }

  const root = path.resolve(expanded);
  let stat = null;
  try {
    stat = fs.statSync(root);
  } catch (error) {
    if (!error || error.code !== 'ENOENT') {
      return { kind: 'invalid', reason: 'unreadable', detail: `${root} 无法读取：${error && error.code}` };
    }
  }

  if (stat && !stat.isDirectory()) {
    return { kind: 'invalid', reason: 'not-a-directory', detail: `${root} 已经存在，但不是文件夹。` };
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
        detail: `${root} 无法创建：${(error && error.code) || 'unknown'}`,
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
    return { kind: 'invalid', reason: 'not-writable', detail: `${root} 不可写，请换一个文件夹。` };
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
        detail: `${marker} 无法读取：${(error && error.code) || 'unknown'}`,
      };
    }
  }
  if (markerStat && !markerStat.isDirectory()) {
    return {
      kind: 'invalid',
      reason: 'vault-not-directory',
      detail: `${marker} 已经存在，但不是文件夹；这里不是一个可用的工作区。`,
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
