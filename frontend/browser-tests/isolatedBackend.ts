import { spawn, type ChildProcess } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { backendPython } from './pythonCommand';
import { join } from 'node:path';

import { request as apiRequest, type APIRequestContext } from '@playwright/test';

/**
 * A backend of one's own, for specs that change **installation-global** state.
 *
 * The Playwright config's shared webServer is right for specs that only read or only
 * touch per-project data. It is wrong for anything that writes model/provider settings:
 * those live under `__global__` in the vault's single `story.sqlite3`, so a spec that
 * points the Agent at a local stub leaves every later spec believing a provider exists —
 * which is exactly how `agent-workspace.spec.ts`'s "fails honestly with
 * provider_unavailable" started failing. Same for a spec that seeds 1,000 documents.
 *
 * So: its own uvicorn, its own throwaway vault, its own port, and the real
 * `frontend/dist` served by that process. Nothing here reaches the author's `./data`.
 */

export type IsolatedBackend = {
  origin: string;
  vault: string;
  api: APIRequestContext;
  stop: () => Promise<void>;
};

export async function startIsolatedBackend(
  port: number,
  extraEnv: Record<string, string> = {},
): Promise<IsolatedBackend> {
  const repoRoot = join(process.cwd(), '..');
  const vault = mkdtempSync(join(tmpdir(), 'storyide-isolated-'));
  const origin = `http://127.0.0.1:${port}`;
  const server: ChildProcess = spawn(
    backendPython(repoRoot),
    ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
    {
      cwd: repoRoot,
      env: {
        ...process.env,
        NOTES_DIR: vault,
        PLUGINS_DIR: join(vault, 'plugins'),
        AUTHENTICATION_ENABLED: 'false',
        PYDANTIC_AI_NO_BANNER: '1',
        STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
        OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
        ...extraEnv,
      },
      stdio: 'ignore',
    },
  );

  const api = await apiRequest.newContext({ baseURL: origin, extraHTTPHeaders: { accept: 'application/json' } });
  const deadline = Date.now() + 90_000;
  for (;;) {
    try {
      if ((await api.get('/health')).ok()) break;
    } catch {
      // still booting
    }
    if (Date.now() > deadline) {
      server.kill('SIGTERM');
      throw new Error(`isolated backend never answered on ${origin}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }

  return {
    origin,
    vault,
    api,
    stop: async () => {
      await api.dispose();
      server.kill('SIGTERM');
    },
  };
}

/** The stub provider's own process, so a spec never depends on another spec's server. */
export function startStubProvider(
  repoRoot: string,
  port: number,
  text: string,
  delaySeconds: number,
  /** JSON 文件：每请求一笔的工具调用计划。没有它，桩只会回正文，审批网关永远不会被触发。 */
  toolPlanFile?: string,
): ChildProcess {
  return spawn(
    backendPython(repoRoot),
    [
      join(repoRoot, 'tests/stub_openai_server.py'),
      '--port',
      String(port),
      '--text',
      text,
      '--delay',
      String(delaySeconds),
      ...(toolPlanFile ? ['--tool-plan-file', toolPlanFile] : []),
    ],
    { cwd: repoRoot, stdio: 'ignore', env: { ...process.env, PYDANTIC_AI_NO_BANNER: '1' } },
  );
}
