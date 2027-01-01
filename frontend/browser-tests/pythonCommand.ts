import { mkdirSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

/**
 * The one place that names the interpreter used to boot a StoryIDE backend for the
 * browser gate.
 *
 * `.venv/bin/python` is the checkout convention on the author's machine. Nothing in CI
 * (or any Windows checkout) has that file, which is why the whole browser gate used to
 * die with `spawn ... .venv/bin/python ENOENT` / exit 127 — four separate call sites each
 * re-typed the literal, so fixing one of them proved nothing about the others.
 *
 * Set `STORYIDE_PYTHON` (absolute path, or a command on PATH such as `python`) to override.
 * `tests/test_release_paths.py` pins that the literal exists in exactly this file.
 */
export function backendPython(repoRoot: string): string {
  const override = process.env.STORYIDE_PYTHON;
  if (override?.trim()) return override;
  return join(repoRoot, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
}

/** User settings must not appear in the manuscript tree, index, or project backups. */
export function isolatedWorkspace(prefix: string) {
  const root = mkdtempSync(join(tmpdir(), 'yx-'));
  const workspace = { root, vault: join(root, prefix + 'vault'), settingsDir: join(root, 'settings') };
  mkdirSync(workspace.vault);
  return workspace;
}

export function isolatedSettings(settingsDir: string) {
  return {
    STORYIDE_API_KEY: '',
    STORYIDE_PROVIDER_CONFIG_KEY: '',
    STORYIDE_MCP_CONFIG_KEY: '',
    STORYIDE_PROVIDER_CONFIG_FILE: join(settingsDir, 'credentials', 'providers.json'),
    OPENCODE_AUTH_FILE: join(settingsDir, 'opencode-auth.json'),
    STORYIDE_SESSION_SECRET_FILE: join(settingsDir, 'credentials', 'session-secret'),
    STORYIDE_PLUGIN_TRUST_FILE: join(settingsDir, 'plugin-trust.json'),
    STORYIDE_MODELS_DEV_CACHE_FILE: join(settingsDir, 'models-dev.json'),
    STORYIDE_MCP_CONFIG_FILE: join(settingsDir, 'credentials', 'mcp-servers.json'),
    STORYIDE_MCP_SECRETS_FILE: join(settingsDir, 'credentials', 'mcp-secrets.json'),
  };
}
