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
  return override && override.trim() ? override : join(repoRoot, '.venv/bin/python');
}
