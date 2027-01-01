'use strict';

/**
 * Own exactly one Python sidecar: spawn it on a free loopback port, wait for a
 * healthy workspace, and make sure it (and anything it spawned) is gone on quit.
 *
 * The supervisor is deliberately free of Electron imports so the lifecycle can be
 * tested against a plain Node child process. `spawn`, `findFreePort` and
 * `waitForHealthy` are injectable for the same reason.
 */

const childProcess = require('node:child_process');
const path = require('node:path');
const { LOOPBACK_HOST, findPreferredFreePort, originFor, waitForHealthy } = require('./ports');

const STDERR_LIMIT = 8192;
const PORT_CONFLICT_PATTERN = /address already in use|eaddrinuse|only one usage of each socket address/i;

function appendBounded(current, chunk, limit = STDERR_LIMIT) {
  const next = `${current}${chunk}`;
  return next.length > limit ? next.slice(next.length - limit) : next;
}

class SidecarError extends Error {
  constructor(code, message, detail) {
    super(message);
    this.name = 'SidecarError';
    this.code = code;
    this.detail = detail || '';
  }
}

class SidecarSupervisor {
  constructor(options = {}) {
    this._spawn = options.spawn || childProcess.spawn;
    this._findFreePort = options.findFreePort || findPreferredFreePort;
    this._waitForHealthy = options.waitForHealthy || waitForHealthy;
    this._sleep = options.sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
    this._logger = options.logger || (() => {});
    this._platform = options.platform || process.platform;
    this._onExit = options.onExit || null;
    // Windows stops the tree with `taskkill /T /F`; injectable so that branch can
    // be tested on a machine that is not Windows.
    this._execFileSync = options.execFileSync || childProcess.execFileSync;
    this._generation = 0;
    this.state = 'stopped';
    this.origin = null;
    this.port = null;
    this.child = null;
    this.stderr = '';
    this._exitInfo = null;
    this._exitWaiters = [];
  }

  get running() {
    return this.state === 'running';
  }

  /**
   * @param {{command: string, args: string[], env: object, cwd?: string,
   *          healthTimeoutMs?: number, portAttempts?: number}} config
   */
  async start(config) {
    if (this.state === 'crashed') {
      // A crashed engine may be restarted deliberately; its dead pid is not a
      // running process.
      this.child = null;
      this._exitInfo = null;
    }
    if (this.state !== 'stopped') {
      throw new SidecarError('sidecar-busy', `sidecar is already ${this.state}`);
    }
    const portAttempts = Math.max(1, Number(config.portAttempts || 3));
    const healthTimeoutMs = Number(config.healthTimeoutMs || 60000);
    let lastError = null;

    for (let attempt = 1; attempt <= portAttempts; attempt += 1) {
      const generation = (this._generation || 0) + 1;
      this._generation = generation;
      this.state = 'starting';
      this.stderr = '';
      this._exitInfo = null;
      const port = await this._findFreePort({ host: LOOPBACK_HOST });
      this.port = port;
      this.origin = originFor(port);
      const env = { ...config.env, PORT: String(port), STORYIDE_HOST: LOOPBACK_HOST };
      this._logger('sidecar.spawn', { attempt, port });

      let child;
      try {
        child = this._spawn(config.command, config.args, {
          cwd: config.cwd,
          env,
          // POSIX: own the process group so a group-wide TERM reaches helper
          // processes. Windows uses `taskkill /T` instead of process groups.
          detached: this._platform !== 'win32',
          stdio: ['ignore', 'pipe', 'pipe'],
          windowsHide: true,
        });
      } catch (error) {
        this.state = 'stopped';
        throw new SidecarError(
          'sidecar-spawn-failed',
          '无法启动本地服务，请重试。',
          `${config.command}: ${(error && error.message) || error}`,
        );
      }

      this.child = child;
      let spawnError = null;
      const exitPromise = new Promise((resolve) => {
        this._exitWaiters.push(resolve);
      });

      const recordExit = (code, signal) => {
        if (this._exitInfo) return;
        this._exitInfo = { code, signal };
        this.stderrSnapshot = this.stderr;
        for (const resolve of this._exitWaiters.splice(0)) resolve(this._exitInfo);
        if (this.state === 'running') {
          // An engine that died while the workspace was open is a named state,
          // not a still-running server the page keeps polling.
          this.state = 'crashed';
          if (typeof this._onExit === 'function') this._onExit({ code, signal, stderr: this.stderr });
        }
      };

      child.once('error', (error) => {
        spawnError = error;
        // A failed spawn (ENOENT, EACCES) never emits `exit`; without this the
        // health gate would sit on a timeout and hide the real cause.
        recordExit(null, null);
      });
      if (child.stdout) {
        child.stdout.setEncoding('utf8');
        child.stdout.on('data', (chunk) => this._logger('sidecar.stdout', chunk.trimEnd()));
      }
      if (child.stderr) {
        child.stderr.setEncoding('utf8');
        child.stderr.on('data', (chunk) => {
          this.stderr = appendBounded(this.stderr, chunk);
          this._logger('sidecar.stderr', chunk.trimEnd());
        });
      }
      child.once('exit', (code, signal) => {
        recordExit(code, signal);
      });

      const health = await Promise.race([
        this._waitForHealthy({
          origin: this.origin,
          timeoutMs: healthTimeoutMs,
          isStopped: () => this._exitInfo !== null,
        }),
        exitPromise.then(() => ({ ok: false, reason: 'sidecar-exited' })),
      ]);

      if (generation !== this._generation) {
        await this._terminate(2000);
        this.state = 'stopped';
        throw new SidecarError('sidecar-cancelled', '本地服务启动已取消。');
      }

      if (health.ok) {
        this.state = 'running';
        this._logger('sidecar.ready', { port });
        return { origin: this.origin, port, health: health.body };
      }

      const exited = this._exitInfo !== null;
      const detail = health.detail || (exited ? '' : String(health.reason || ''));
      await this._terminate();

      if (spawnError) {
        this.state = 'stopped';
        throw new SidecarError(
          'sidecar-spawn-failed',
          '无法启动本地服务，请重试。',
          spawnError.message || String(spawnError),
        );
      }

      const rawReason = String(health.reason || 'failed').replace(/_/g, '-');
      lastError = new SidecarError(
        rawReason.startsWith('sidecar-') ? rawReason : `sidecar-${rawReason}`,
        exited ? '本地服务在启动时意外退出，请重试。' : '本地服务尚未就绪，暂时无法打开工作区。',
        [detail, this.stderr.trim()].filter(Boolean).join('\n'),
      );

      const portConflict = PORT_CONFLICT_PATTERN.test(this.stderr) || PORT_CONFLICT_PATTERN.test(detail);
      if (!portConflict || attempt === portAttempts) {
        this.state = 'stopped';
        throw lastError;
      }
      this._logger('sidecar.port-conflict', { attempt, port });
      await this._sleep(50 * attempt);
    }

    this.state = 'stopped';
    throw lastError || new SidecarError('sidecar-failed', '本地服务启动失败。');
  }

  /**
   * Stop the sidecar: cancel politely, then enforce the deadline.
   * @returns {Promise<{exited: boolean, forced: boolean, code: number|null, signal: string|null}>}
   */
  async stop(options = {}) {
    // Cancel an in-flight start: without this a slow health check could flip the
    // state back to `running` after the author already quit.
    this._generation = (this._generation || 0) + 1;
    if (this.state === 'stopped' || !this.child) {
      return { exited: true, forced: false, code: null, signal: null };
    }
    this.state = 'stopping';
    const timeoutMs = Number(options.timeoutMs == null ? 5000 : options.timeoutMs);
    const result = await this._terminate(timeoutMs);
    this.state = 'stopped';
    this.origin = null;
    this.port = null;
    this._logger('sidecar.stopped', result);
    return result;
  }

  /** Resolve when the current child exits; used by the main process to report crashes. */
  waitForExit() {
    if (this._exitInfo) return Promise.resolve(this._exitInfo);
    return new Promise((resolve) => this._exitWaiters.push(resolve));
  }

  async _terminate(timeoutMs = 5000) {
    const child = this.child;
    if (!child || this._exitInfo) {
      this.child = null;
      return {
        exited: true,
        forced: false,
        code: this._exitInfo ? this._exitInfo.code : null,
        signal: this._exitInfo ? this._exitInfo.signal : null,
      };
    }
    const exited = new Promise((resolve) => {
      if (this._exitInfo) resolve(this._exitInfo);
      else child.once('exit', (code, signal) => resolve({ code, signal }));
    });

    this._signalGroup(child, 'SIGTERM');
    const graceful = await Promise.race([exited, this._sleep(timeoutMs).then(() => null)]);
    if (graceful) {
      this.child = null;
      // On Windows the first signal already invokes taskkill /T /F.
      return { exited: true, forced: this._platform === 'win32', code: graceful.code, signal: graceful.signal };
    }

    this._signalGroup(child, 'SIGKILL');
    const killed = await Promise.race([exited, this._sleep(2000).then(() => null)]);
    this.child = null;
    return {
      exited: Boolean(killed),
      forced: true,
      code: killed ? killed.code : null,
      signal: killed ? killed.signal : null,
    };
  }

  _signalGroup(child, signal) {
    if (!child || !child.pid) return;
    if (this._platform === 'win32') {
      try {
        this._execFileSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], {
          stdio: 'ignore',
          windowsHide: true,
        });
      } catch {
        try {
          child.kill(signal);
        } catch {
          /* already gone */
        }
      }
      return;
    }
    try {
      // Negative pid = the whole process group (the child was detached).
      process.kill(-child.pid, signal);
    } catch {
      try {
        child.kill(signal);
      } catch {
        /* already gone */
      }
    }
  }
}

/**
 * Build the environment the sidecar needs. Everything the backend must not infer
 * from its working directory is passed explicitly.
 */
function sidecarEnvironment(base, config) {
  const env = {
    ...base,
    NOTES_DIR: path.resolve(config.workspaceRoot),
    PLUGINS_DIR: path.resolve(config.pluginsDir),
    STORYIDE_CONFIG_FILE: path.resolve(config.configFile),
    STORYIDE_RESOURCE_ROOT: path.resolve(config.resourceRoot),
    STORYIDE_HOST: LOOPBACK_HOST,
    // Desktop never enables the provider canary or demo mode by accident.
    DEMO_MODE: 'false',
    PYTHONUNBUFFERED: '1',
    PYTHONIOENCODING: 'utf-8',
  };
  if (config.llamaServerPath && !base.STORYIDE_LLAMA_SERVER) {
    env.STORYIDE_LLAMA_SERVER = path.resolve(config.llamaServerPath);
    env.STORYIDE_LLAMA_BUNDLED = '1';
  }
  return env;
}

module.exports = {
  SidecarError,
  SidecarSupervisor,
  appendBounded,
  sidecarEnvironment,
};
