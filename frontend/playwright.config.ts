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
      PYDANTIC_AI_NO_BANNER: '1',
      STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'providers.json'),
      OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
    },
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
