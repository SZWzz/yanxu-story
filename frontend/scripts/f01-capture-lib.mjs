/**
 * F01 采集器的共用部分：起一个只属于这一趟的临时 vault 后端，并开一页稳定量得到的界面。
 *
 * 两份采集器（界面基线、场景补采）都要这段。它以前只长在基线脚本里 —— 复制一份是这棵树
 * 明确记过的教训：四个调用处各写一遍解释器字面量，修好一个对另外三个什么也没证明。
 */
import { spawn } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { request as apiRequest, chromium } from '@playwright/test';

export const FRONTEND_ROOT = resolve(import.meta.dirname, '..');
export const REPO_ROOT = resolve(FRONTEND_ROOT, '..');

export function requireInterpreter() {
  const python = (process.env.STORYIDE_PYTHON ?? '').trim();
  if (!python) {
    console.error('需要 STORYIDE_PYTHON：指向一个装好 StoryIDE 依赖的 Python 解释器。');
    process.exit(2);
  }
  return python;
}

/** 后端解释器字面量只从环境读，理由见 requireInterpreter。 */
export async function bootBackend({ python, port, prefix }) {
  const origin = `http://127.0.0.1:${port}`;
  const vault = mkdtempSync(join(tmpdir(), `storyide-${prefix}-`));
  const server = spawn(
    python,
    ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
    {
      cwd: REPO_ROOT,
      stdio: 'ignore',
      env: {
        ...process.env,
        NOTES_DIR: vault,
        PLUGINS_DIR: join(vault, 'plugins'),
        AUTHENTICATION_ENABLED: 'false',
        PYDANTIC_AI_NO_BANNER: '1',
        STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
        OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
      },
    },
  );
  const api = await apiRequest.newContext({
    baseURL: origin,
    extraHTTPHeaders: { accept: 'application/json' },
  });
  const deadline = Date.now() + 90_000;
  for (;;) {
    try {
      if ((await api.get('/health')).ok()) break;
    } catch {
      /* still booting */
    }
    if (Date.now() > deadline) {
      server.kill('SIGTERM');
      throw new Error(`临时后端没起来：${origin}`);
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  const config = await (await api.get('/api/config')).json();
  return {
    origin,
    vault,
    api,
    config,
    projectId: config.story.projectId,
    stop: async () => {
      await api.dispose();
      server.kill('SIGTERM');
    },
    /** unknown 那一格要真的把进程打死再重启，所以重启也归这里管。 */
    kill: () => new Promise((done) => server.once('exit', done).kill('SIGKILL')),
    restart: async () => {
      const next = spawn(
        python,
        ['-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'],
        {
          cwd: REPO_ROOT,
          stdio: 'ignore',
          env: {
            ...process.env,
            NOTES_DIR: vault,
            PLUGINS_DIR: join(vault, 'plugins'),
            AUTHENTICATION_ENABLED: 'false',
            PYDANTIC_AI_NO_BANNER: '1',
            STORYIDE_PROVIDER_CONFIG_FILE: join(vault, 'credentials', 'providers.json'),
            OPENCODE_AUTH_FILE: join(vault, 'opencode-auth.json'),
          },
        },
      );
      const deadline = Date.now() + 90_000;
      for (;;) {
        try {
          const probe = await apiRequest.newContext({ baseURL: origin });
          const ok = (await probe.get('/health').catch(() => ({ ok: () => false }))).ok();
          await probe.dispose();
          if (ok) break;
        } catch {
          /* still booting */
        }
        if (Date.now() > deadline) throw new Error(`重启后的后端没起来：${origin}`);
        await new Promise((r) => setTimeout(r, 250));
      }
      return next;
    },
  };
}

/**
 * 桩 Provider：一个只讲 OpenAI 那条 wire 协议的本地服务。
 * 工具计划是「列表的列表」，每次请求取一笔 —— 没有它审批网关永远不会被触发。
 */
export function startStubProvider({ python, port, text, delaySeconds, toolPlanFile }) {
  const args = [
    join(REPO_ROOT, 'tests/stub_openai_server.py'),
    '--port',
    String(port),
    '--text',
    text,
    '--delay',
    String(delaySeconds),
    ...(toolPlanFile ? ['--tool-plan-file', toolPlanFile] : []),
  ];
  const child = spawn(python, args, {
    cwd: REPO_ROOT,
    stdio: 'ignore',
    env: { ...process.env, PYDANTIC_AI_NO_BANNER: '1' },
  });
  return { child, origin: `http://127.0.0.1:${port}` };
}

export async function waitStubReady(origin, timeoutMs = 30_000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    try {
      const res = await fetch(`${origin}/v1/models`);
      if (res.ok) return true;
    } catch {
      /* still booting */
    }
    if (Date.now() > deadline) return false;
    await new Promise((r) => setTimeout(r, 200));
  }
}

export const THEME_KEY = 'storyide.theme.v1';
export const LAYOUT_KEY = 'storyide.layout.v1';

/**
 * 开一页并等到侧栏出现。不用 networkidle：会话时间线是一条活的 SSE，永远静不下来。
 */
export async function openWorkspace(browser, { origin, viewport, theme, initLayout }) {
  const ctx = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height } });
  await ctx.addInitScript(
    ([themeKey, themeValue, layoutKey, layoutValue]) => {
      if (themeValue) localStorage.setItem(themeKey, themeValue);
      if (layoutValue) localStorage.setItem(layoutKey, layoutValue);
    },
    [THEME_KEY, theme ?? 'light', LAYOUT_KEY, initLayout ?? null],
  );
  const page = await ctx.newPage();
  await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('aside[aria-label="项目与创作任务"]');
  await page.waitForTimeout(500); // 折叠动效 180ms，量稳态
  return { ctx, page };
}

export const launchBrowser = () => chromium.launch();
