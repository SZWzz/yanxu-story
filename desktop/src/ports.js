'use strict';

/**
 * Loopback-only port choice and the health gate that decides when the window
 * may show the workspace.
 *
 * Two rules matter here:
 *  - the bind address is never configurable to `0.0.0.0`; the desktop shell is a
 *    local-first app and exposes no LAN surface;
 *  - a 200 from `/health` is not enough. A degraded story store or a missing UI
 *    build is a broken install, not an empty workspace, so it is reported as an
 *    error instead of being rendered as success.
 */

const net = require('node:net');

const LOOPBACK_HOST = '127.0.0.1';
const PREFERRED_PORTS = [47865, 47866, 47867, 47868, 47869];

function tryListenPort(port, options = {}) {
  const host = options.host || LOOPBACK_HOST;
  const netImpl = options.net || net;
  return new Promise((resolve, reject) => {
    const server = netImpl.createServer();
    server.unref();
    server.once('error', reject);
    server.listen({ port, host, exclusive: true }, () => {
      const address = server.address();
      const boundPort = address && typeof address === 'object' ? address.port : null;
      server.close(() => {
        if (!boundPort) reject(new Error('could not determine a free loopback port'));
        else resolve(boundPort);
      });
    });
  });
}

function findFreePort(options = {}) {
  return tryListenPort(0, options);
}

/**
 * Prefer a small stable loopback port pool so restarts keep the same origin
 * (and therefore keep browser localStorage preferences). Falls back to OS
 * ephemeral port 0 when all preferred ports are occupied.
 */
async function findPreferredFreePort(options = {}) {
  const preferred = Array.isArray(options.preferredPorts) ? options.preferredPorts : PREFERRED_PORTS;
  for (const port of preferred) {
    if (!Number.isInteger(port) || port <= 0 || port >= 65536) continue;
    try {
      return await tryListenPort(port, options);
    } catch {
      // Occupied or disallowed on this machine; try the next preferred port.
    }
  }
  return findFreePort(options);
}

function originFor(port, host = LOOPBACK_HOST) {
  return `http://${host}:${port}`;
}

function classifyHealth(body) {
  if (!body || typeof body !== 'object') return { ready: false, reason: 'malformed', detail: '' };
  const uiBuilt = !(body.ui && body.ui.built === false);
  if (body.status === 'healthy' && body.ready !== false && uiBuilt) {
    return { ready: true, reason: 'healthy', detail: '' };
  }
  if (!uiBuilt) {
    return {
      ready: false,
      reason: 'ui-not-built',
      detail: '安装包缺少前端构建产物（frontend/dist）；这不是空工作区。',
    };
  }
  return {
    ready: false,
    reason: 'degraded',
    detail: String(body.status || 'unknown'),
  };
}

/**
 * Poll `GET /health` until it reports a healthy, built workspace.
 *
 * `isStopped` lets the caller abort the wait when the child dies first; the
 * caller turns that into a specific `sidecar-exited` error rather than a
 * timeout that hides the real cause.
 */
async function waitForHealthy(options = {}) {
  const origin = options.origin;
  if (!origin) throw new Error('waitForHealthy requires origin');
  const timeoutMs = options.timeoutMs == null ? 60000 : Number(options.timeoutMs);
  const intervalMs = options.intervalMs == null ? 250 : Number(options.intervalMs);
  const requestTimeoutMs = options.requestTimeoutMs == null ? 2000 : Number(options.requestTimeoutMs);
  const fetchImpl = options.fetchImpl || globalThis.fetch;
  const sleep = options.sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const now = options.now || (() => Date.now());
  const signal = options.signal;
  const started = now();

  let lastReason = 'never-answered';
  while (now() - started < timeoutMs) {
    if (options.isStopped && options.isStopped()) {
      return { ok: false, reason: 'sidecar-exited', detail: lastReason };
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), requestTimeoutMs);
    try {
      const response = await fetchImpl(`${origin}/health`, {
        headers: { accept: 'application/json' },
        signal: controller.signal,
      });
      if (response.ok) {
        const body = await response.json().catch(() => null);
        const verdict = classifyHealth(body);
        if (verdict.ready) return { ok: true, body };
        lastReason = `${verdict.reason}: ${verdict.detail}`.trim();
        return { ok: false, reason: verdict.reason, detail: verdict.detail };
      }
      lastReason = `http ${response.status}`;
    } catch (error) {
      lastReason = (error && error.name === 'AbortError') ? 'timeout' : `unreachable: ${(error && error.code) || 'error'}`;
    } finally {
      clearTimeout(timer);
    }
    if (signal && signal.aborted) return { ok: false, reason: 'cancelled', detail: lastReason };
    await sleep(intervalMs);
  }

  return { ok: false, reason: 'timeout', detail: lastReason };
}

module.exports = {
  LOOPBACK_HOST,
  PREFERRED_PORTS,
  classifyHealth,
  findFreePort,
  findPreferredFreePort,
  originFor,
  waitForHealthy,
};
