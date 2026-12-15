import { defineConfig } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { backendPython } from './browser-tests/pythonCommand';

// A throwaway vault: these runs must never point at the author's ./data.
const vault = mkdtempSync(join(tmpdir(), 'storyide-e2e-'));
const port = 4173;
// The interpreter that serves the backend comes from pythonCommand.ts: the webServer here
// and every per-spec backend spawn must agree on it. Hard-coding it made the whole browser
// gate die on CI (that job installs into its own Python and has no `.venv` directory), and
// four duplicated literals meant fixing one proved nothing about the others.
// Override with STORYIDE_PYTHON.
const python = backendPython(join(process.cwd(), '..'));

export default defineConfig({
  testDir: './browser-tests',
  outputDir: './test-results',
  globalSetup: './browser-tests/dist-staleness.setup.ts',
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  // 默认 30s 对两条已知慢的 spec 太紧（2026-11-26 实测：`capability-status` 25.6s、
  // `perf-budget` 26.3s —— 离 30s 只差 4s，机器稍慢就红，而失败信息只会说「超时」）。
  // 60s 是给它们留余量，不是掩盖问题：真正该快的 spec 仍在几秒内完成。
  timeout: 60_000,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
  },
  webServer: {
    // The production entry point serves the built bundle: this is the gate that
    // proves the backend consumes frontend/dist rather than a dev server.
    command: `${python} -m uvicorn backend.main:app --host 127.0.0.1 --port ${port}`,
    cwd: join(process.cwd(), '..'),
    env: {
      NOTES_DIR: vault,
      PLUGINS_DIR: join(vault, 'plugins'),
      AUTHENTICATION_ENABLED: 'false',
      // The gate must not inherit the repository's account-service setting. `config.yaml`
      // carries a real `identity.url` for the author's own machine (bfdfa757); with it
      // non-empty the engine demands an account session and every `/api/*` in the
      // throwaway vault answers 401 — measured 283 failed / 5 passed, with failures that
      // only said "Cannot read properties of undefined (reading 'projectId')".
      STORYIDE_IDENTITY_URL: '',
      PYDANTIC_AI_NO_BANNER: '1',
      STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'providers.json'),
      // Plugin trust must not leak into the author's real user config during the gate.
      STORYIDE_PLUGIN_TRUST_FILE: join(vault, 'plugin-trust.json'),
      OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
    },
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
