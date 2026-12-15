import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { backendPython } from './pythonCommand';
import { delimiter, join } from 'node:path';

import { request as apiRequest, type APIRequestContext } from '@playwright/test';
import { ensureExistingStoryWorkspace } from './existing-story-workspace';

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
  restart: () => Promise<void>;
};

export async function startIsolatedBackend(
  port: number,
  extraEnv: Record<string, string> = {},
  appTarget = 'backend.main:app',
  options: { ensureWorkspace?: boolean } = {},
): Promise<IsolatedBackend> {
  const repoRoot = join(process.cwd(), '..');
  const vault = mkdtempSync(join(tmpdir(), 'storyide-isolated-'));
  const origin = `http://127.0.0.1:${port}`;
  const testImportPath = appTarget === 'backend.main:app'
    ? undefined
    : [join(repoRoot, 'tests'), process.env.PYTHONPATH].filter(Boolean).join(delimiter);
  const startServer = (): ChildProcess => spawn(
    backendPython(repoRoot),
    ['-m', 'uvicorn', appTarget, '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
    {
      cwd: repoRoot,
      env: {
        ...process.env,
        NOTES_DIR: vault,
        PLUGINS_DIR: join(vault, 'plugins'),
        AUTHENTICATION_ENABLED: 'false',
        // Same reason as `playwright.config.ts`: the repository `config.yaml` sets a real
        // `identity.url` for the author's machine, and inheriting it turns every request
        // in this throwaway vault into a 401. A spec that wants account mode passes its
        // own value through `extraEnv`.
        STORYIDE_IDENTITY_URL: '',
        PYDANTIC_AI_NO_BANNER: '1',
        STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
        OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
        ...(testImportPath ? { PYTHONPATH: testImportPath } : {}),
        ...extraEnv,
      },
      stdio: 'ignore',
    },
  );
  let server = startServer();

  const api = await apiRequest.newContext({ baseURL: origin, extraHTTPHeaders: { accept: 'application/json' } });
  const waitUntilReady = async () => {
    const deadline = Date.now() + 90_000;
    for (;;) {
      try {
        if ((await api.get('/health')).ok()) return;
      } catch {
        // still booting
      }
      if (server.exitCode !== null || server.signalCode !== null) {
        throw new Error(`isolated backend exited before becoming ready (code=${server.exitCode}, signal=${server.signalCode})`);
      }
      if (Date.now() > deadline) {
        await stopServer();
        throw new Error(`isolated backend never answered on ${origin}`);
      }
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  };
  const stopServer = async (signal: 'SIGTERM' | 'SIGKILL' = 'SIGTERM') => {
    const current = server;
    if (current.exitCode !== null || current.signalCode !== null) return;
    const exited = new Promise<void>((resolve) => current.once('exit', () => resolve()));
    if (!current.kill(signal)) return;
    if (signal === 'SIGKILL') {
      await exited;
      return;
    }
    const graceful = await Promise.race([
      exited.then(() => true),
      new Promise<false>((resolve) => setTimeout(() => resolve(false), 5_000)),
    ]);
    if (!graceful && current.exitCode === null && current.signalCode === null) {
      current.kill('SIGKILL');
      await exited;
    }
  };
  await waitUntilReady();
  try {
    // Runtime specs open an existing work; first-use initialization has its own empty backend.
    // Auth-enabled backends have no anonymous /api/config, so their specs opt out.
    if (options.ensureWorkspace !== false) {
      await ensureExistingStoryWorkspace(api);
    }
  } catch (error) {
    await stopServer();
    await api.dispose();
    throw error;
  }

  return {
    origin,
    vault,
    api,
    stop: async () => {
      await stopServer();
      await api.dispose();
    },
    restart: async () => {
      // Simulate an unexpected process loss so durable `running` work is recovered as unknown.
      await stopServer('SIGKILL');
      server = startServer();
      await waitUntilReady();
    },
  };
}

/** Seed a durable compression outcome in the isolated vault without starting a Provider call. */
export function seedContextCompression(
  vault: string,
  projectId: string,
  sessionId: string,
  operationId: string,
  status: 'running' | 'preview_ready' | 'failed' = 'running',
): void {
  const repoRoot = join(process.cwd(), '..');
  const script = [
    'import sys',
    'from backend.agent_store import AgentStore',
    'from backend.story_state import StoryStateStore',
    'vault, project_id, session_id, operation_id, status = sys.argv[1:]',
    'store = AgentStore(StoryStateStore(vault, project_id=project_id))',
    'fingerprint = store.session_history_fingerprint(session_id)',
    'operation, created = store.create_context_compression_operation(',
    '    session_id, operation_id=operation_id, request_hash="isolated-restart-seed",',
    '    source_history_fingerprint=fingerprint, covered_history_fingerprint=fingerprint,',
    '    scope_fingerprint="c" * 64, covered_message_count=0, expected_checkpoint_version=0,',
    ')',
    'if status == "preview_ready":',
    '    operation = store.complete_context_compression(operation_id, summary="重启后保留的摘要")',
    'elif status == "failed":',
    '    operation = store.set_context_compression_status(',
    '        operation_id, status="failed", error_code="provider_failed",',
    '        error_message="模拟 Provider 摘要失败",',
    '    )',
    'if not created or operation["status"] != status:',
    '    raise SystemExit(f"expected a newly seeded {status} compression")',
    'print(operation["operation_id"], operation["status"])',
  ].join('\n');
  const result = spawnSync(
    backendPython(repoRoot),
    ['-c', script, vault, projectId, sessionId, operationId, status],
    { cwd: repoRoot, encoding: 'utf-8' },
  );
  if (result.status !== 0) {
    throw new Error(`could not seed isolated running compression: ${result.stderr || result.error?.message || result.status}`);
  }
  if (result.stdout.trim() !== `${operationId} ${status}`) {
    throw new Error(`expected isolated compression to be ${status}, got ${result.stdout.trim() || 'no result'}`);
  }
}

/**
 * Move one running attempt past its lease deadline for a recovery browser path.
 * This only accepts the isolated backend's temp vault, never the app's normal data dir.
 */
export function expireAgentAttemptLease(vault: string, attemptId: string): void {
  const repoRoot = join(process.cwd(), '..');
  const script = [
    'import sqlite3, sys',
    'db = sqlite3.connect(sys.argv[1], timeout=10)',
    'cursor = db.execute("UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND status = ?",',
    '    ("2000-01-01T00:00:00+00:00", sys.argv[2], "running"))',
    'db.commit()',
    'print(cursor.rowcount)',
    'db.close()',
  ].join('\n');
  const result = spawnSync(
    backendPython(repoRoot),
    ['-c', script, join(vault, '.storyide', 'agent.sqlite3'), attemptId],
    { cwd: repoRoot, encoding: 'utf-8' },
  );
  if (result.status !== 0) {
    throw new Error(`could not expire isolated Agent attempt lease: ${result.stderr || result.error?.message || result.status}`);
  }
  if (result.stdout.trim() !== '1') {
    throw new Error(`expected to expire one running Agent attempt lease, got ${result.stdout.trim() || 'no result'}`);
  }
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
